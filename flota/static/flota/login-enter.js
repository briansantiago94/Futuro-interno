/* Ingreso: el panel de marca se expande hasta cubrir la pantalla, muestra un círculo de
 * carga y la app abre después de al menos 5 segundos (le da tiempo al servidor a
 * despertarse). Si el ingreso falla, el panel vuelve a su lugar y se muestra el error. */
(() => {
    const doc = document;
    const panel = doc.querySelector(".login-brand-panel");
    const access = doc.querySelector(".login-access-panel");
    if (!panel || !access || typeof window.fetch !== "function") return;
    const MIN_WAIT_MS = 5000;
    const EXPAND_MS = 1100;
    const loginPath = window.location.pathname;
    let busy = false;
    let holder = null;

    const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));
    const coverTop = () => doc.querySelector(".desktop-titlebar")?.getBoundingClientRect().bottom || 0;

    const status = doc.createElement("div");
    status.className = "login-entering";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    status.innerHTML = '<span class="login-entering-spinner" aria-hidden="true"></span><span class="login-entering-text"></span>';
    const statusText = status.querySelector(".login-entering-text");

    const px = (value) => (typeof value === "number" ? `${value}px` : value);
    const place = (box) => {
        panel.style.top = px(box.top);
        panel.style.left = px(box.left);
        panel.style.width = px(box.width);
        panel.style.height = px(box.height);
    };

    const expand = () => {
        // Cierra el teclado del celular: con el teclado abierto (o con zoom sobre el campo)
        // el área visible es más chica que la pantalla.
        if (doc.activeElement instanceof HTMLElement) doc.activeElement.blur();
        const box = panel.getBoundingClientRect();
        // Un hueco del mismo tamaño mantiene el resto de la pantalla en su lugar.
        holder = doc.createElement("div");
        holder.className = "login-brand-holder";
        holder.style.minHeight = `${box.height}px`;
        panel.before(holder);
        panel.classList.add("is-floating");
        place(box);
        panel.getBoundingClientRect();
        panel.classList.add("is-covering");
        // Medidas de la pantalla completa (no del área visible del momento): con teclado o zoom
        // el panel igual termina cubriendo todo y se ajusta solo si la pantalla cambia.
        const top = coverTop();
        place({ top, left: 0, width: "100vw", height: `calc(100dvh - ${top}px)` });
        statusText.textContent = "Ingresando…";
        panel.append(status);
        doc.body.classList.add("is-entering");
    };

    const collapse = async () => {
        if (!holder) return;
        doc.body.classList.remove("is-entering");
        place(holder.getBoundingClientRect());
        await sleep(EXPAND_MS);
        panel.classList.remove("is-floating", "is-covering");
        panel.removeAttribute("style");
        status.remove();
        holder.remove();
        holder = null;
    };

    const failureText = async (response) => {
        try {
            if ((response.headers.get("content-type") || "").includes("application/json")) {
                return (await response.json()).error || "";
            }
            const page = new DOMParser().parseFromString(await response.text(), "text/html");
            return Array.from(page.querySelectorAll(".login-access-panel .message.error, .login-access-panel .message"))
                .map((node) => node.textContent.trim()).find(Boolean) || "";
        } catch {
            return "";
        }
    };

    const showError = (form, text) => {
        access.querySelectorAll(".message.error, .messages").forEach((node) => node.remove());
        const message = doc.createElement("p");
        message.className = "message error";
        message.setAttribute("role", "alert");
        message.textContent = text;
        access.querySelector(".login-heading")?.after(message);
        const password = form.querySelector('input[type="password"]');
        if (password) { password.value = ""; password.focus(); }
    };

    const restoreButton = (form, label) => {
        const button = form.querySelector('button[type="submit"], button:not([type])');
        form.removeAttribute("aria-busy");
        if (button) { button.disabled = false; button.textContent = label; }
    };

    // En captura: corre antes que los otros manejadores del formulario.
    doc.addEventListener("submit", async (event) => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || !access.contains(form) || (form.method || "").toLowerCase() !== "post") return;
        event.preventDefault();
        if (busy) return;
        busy = true;
        const button = form.querySelector('button[type="submit"], button:not([type])');
        const label = button?.textContent || "Entrar";
        const body = new FormData(form);
        const started = performance.now();
        expand();
        const later = window.setTimeout(() => { statusText.textContent = "Preparando todo…"; }, 2600);
        let response = null;
        try {
            response = await fetch(form.action || window.location.href, { method: "POST", body, credentials: "same-origin" });
        } catch {
            response = null;
        }
        const finalPath = response ? new URL(response.url, window.location.href).pathname : "";
        const ok = Boolean(response && response.ok && response.redirected && finalPath !== loginPath);
        if (ok) {
            // El ingreso fue por detrás: se le pide al navegador que ofrezca guardar la contraseña
            // (Chrome, Edge y Android). Safari y Firefox la detectan solos al cambiar de página.
            if ("PasswordCredential" in window && navigator.credentials?.store) {
                try { await navigator.credentials.store(new window.PasswordCredential(form)); } catch { /* el usuario puede rechazarlo */ }
            }
            await sleep(Math.max(0, MIN_WAIT_MS - (performance.now() - started)));
            // La marca ya se mostró: la app abre sin repetir la pantalla de bienvenida.
            try { window.sessionStorage.setItem("futuro-opened", "1"); } catch { /* sin almacenamiento */ }
            window.location.replace(response.url);
            return;
        }
        const text = response ? await failureText(response) : "No se pudo conectar con el servidor. Revisá la conexión e intentá de nuevo.";
        // El panel termina de expandirse antes de volver, para que el movimiento no se corte.
        await sleep(Math.max(0, EXPAND_MS + 300 - (performance.now() - started)));
        window.clearTimeout(later);
        await collapse();
        restoreButton(form, label);
        showError(form, text || "No se pudo ingresar. Revisá los datos e intentá de nuevo.");
        busy = false;
    }, true);

    // Al volver con "Atrás" desde la app, la pantalla de ingreso aparece normal.
    window.addEventListener("pageshow", (event) => {
        if (!event.persisted) return;
        doc.body.classList.remove("is-entering");
        panel.classList.remove("is-floating", "is-covering");
        panel.removeAttribute("style");
        status.remove();
        holder?.remove();
        holder = null;
        busy = false;
    });
})();
