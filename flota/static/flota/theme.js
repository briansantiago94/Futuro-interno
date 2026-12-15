/* Runs before styles: apply the stored, inherited or system theme before first paint. */
(() => {
    const script = document.currentScript;
    const key = "futuro-theme";
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const read = () => { try { return window.localStorage.getItem(key); } catch { return null; } };
    const inherited = () => {
        try { return window.parent !== window && window.parent.FuturoTheme ? window.parent.FuturoTheme.get() : null; }
        catch { return null; }
    };
    const preferred = () => {
        const value = inherited() || read();
        return value === "dark" || value === "light" ? value : media.matches ? "dark" : "light";
    };
    const apply = (theme) => {
        const dark = theme === "dark";
        if (dark) document.documentElement.dataset.theme = "dark";
        else delete document.documentElement.dataset.theme;
        document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
            const label = dark ? "Cambiar a modo claro" : "Cambiar a modo oscuro";
            button.setAttribute("aria-label", label);
            button.setAttribute("title", label);
            button.setAttribute("aria-pressed", String(dark));
        });
        document.querySelectorAll("iframe.app-form-frame").forEach((frame) => {
            try { frame.contentWindow?.FuturoTheme?.apply(dark ? "dark" : "light"); } catch { /* same-origin forms only */ }
        });
    };
    window.FuturoTheme = {
        get: () => document.documentElement.dataset.theme === "dark" ? "dark" : "light",
        apply,
        toggle() {
            const theme = this.get() === "dark" ? "light" : "dark";
            try { window.localStorage.setItem(key, theme); } catch { /* preference still works for this document */ }
            apply(theme);
            return theme;
        },
    };
    apply(preferred());
    // Sin zoom: la app se usa como una aplicación, no como un documento.
    // Ctrl + rueda y Ctrl +/-/0 en la PC; pellizco y doble toque en el celular.
    window.addEventListener("wheel", (event) => { if (event.ctrlKey || event.metaKey) event.preventDefault(); }, { passive: false });
    window.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && ["+", "-", "=", "_", "0", "Add", "Subtract"].includes(event.key)) event.preventDefault();
    });
    ["gesturestart", "gesturechange", "gestureend"].forEach((name) => document.addEventListener(name, (event) => event.preventDefault(), { passive: false }));
    document.addEventListener("touchmove", (event) => { if (event.touches.length > 1) event.preventDefault(); }, { passive: false });
    // Pantalla de marca sólo al abrir la app (una vez por sesión, nunca en formularios embebidos).
    try {
        const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (script?.dataset.splash === "1" && window.parent === window && !calm && !window.sessionStorage.getItem("futuro-opened")) {
            document.documentElement.classList.add("is-first-load");
            window.sessionStorage.setItem("futuro-opened", "1");
        }
    } catch { /* sin almacenamiento: sin pantalla de marca */ }
    document.addEventListener("DOMContentLoaded", () => apply(window.FuturoTheme.get()));
    window.addEventListener("storage", (event) => { if (event.key === key || event.key === null) apply(preferred()); });
    media.addEventListener("change", () => { if (!["dark", "light"].includes(read())) apply(preferred()); });
})();
