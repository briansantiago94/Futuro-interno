/* Asistencia de hoy: trae las fichadas nuevas cada 20 segundos sin recargar la página. */
(() => {
    if (!document.querySelector("[data-attendance-live]")) return;
    const regions = () => [...document.querySelectorAll("[data-live-region]")];
    // No se reemplaza nada mientras alguien está usando la pantalla (menú abierto, campo enfocado, diálogo).
    const busy = () => document.querySelector("dialog[open]") || regions().some((region) =>
        region.querySelector("details[open]") || (document.activeElement && document.activeElement !== document.body && region.contains(document.activeElement)));
    let running = false;
    const refresh = async () => {
        if (running || document.hidden || busy()) return;
        running = true;
        try {
            const response = await fetch(window.location.href, { credentials: "same-origin", cache: "no-store" });
            if (!response.ok || response.redirected) return;
            const fresh = new DOMParser().parseFromString(await response.text(), "text/html");
            for (const region of regions()) {
                const next = fresh.querySelector(`[data-live-region="${region.dataset.liveRegion}"]`);
                if (next && next.innerHTML !== region.innerHTML) region.replaceWith(document.importNode(next, true));
            }
        } catch { /* sin conexión: se reintenta en la próxima vuelta */ } finally {
            running = false;
        }
    };
    window.setInterval(refresh, 20 * 1000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
