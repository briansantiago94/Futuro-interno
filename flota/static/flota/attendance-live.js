/* Asistencia de hoy: cada 10 segundos pregunta sólo si hay novedades (una respuesta mínima)
   y recién entonces trae la página para cambiar lo que cambió. Con la pestaña oculta no pregunta. */
(() => {
    if (!document.querySelector("[data-attendance-live]")) return;
    const CHECK_MS = 10 * 1000;
    // Por las dudas (correcciones manuales, nombres): una actualización completa cada 5 minutos.
    const FULL_MS = 5 * 60 * 1000;
    let lastFull = Date.now();
    const liveSection = () => document.querySelector("[data-attendance-live]");
    const regions = () => [...document.querySelectorAll("[data-live-region]")];
    // No se reemplaza nada mientras alguien está usando la pantalla (menú abierto, campo enfocado, diálogo).
    const busy = () => document.querySelector("dialog[open]") || regions().some((region) =>
        region.querySelector("details[open]") || (document.activeElement && document.activeElement !== document.body && region.contains(document.activeElement)));
    let running = false;
    const refresh = async () => {
        if (running || document.hidden || busy()) return;
        running = true;
        try {
            const section = liveSection();
            const url = section && section.dataset.liveVersionUrl;
            if (url && Date.now() - lastFull < FULL_MS) {
                const check = await fetch(url, { credentials: "same-origin", cache: "no-store" });
                if (!check.ok || check.redirected) return;
                const { version } = await check.json();
                if (version === section.dataset.liveVersion) return;
            }
            lastFull = Date.now();
            const response = await fetch(window.location.href, { credentials: "same-origin", cache: "no-store" });
            if (!response.ok || response.redirected) return;
            const fresh = new DOMParser().parseFromString(await response.text(), "text/html");
            // La versión se actualiza aunque la lista no haya cambiado (por ejemplo, sólo el estado).
            const freshSection = fresh.querySelector("[data-attendance-live]");
            if (freshSection && liveSection()) liveSection().dataset.liveVersion = freshSection.dataset.liveVersion || "";
            for (const region of regions()) {
                const next = fresh.querySelector(`[data-live-region="${region.dataset.liveRegion}"]`);
                if (!next || next.innerHTML === region.innerHTML) continue;
                const before = [...region.querySelectorAll(".attendance-kpi > strong")].map((node) => Number(node.textContent.replace(/\D/g, "")));
                const replacement = document.importNode(next, true);
                region.replaceWith(replacement);
                // Un número que cambió "rueda" hacia arriba o hacia abajo, como un contador.
                replacement.querySelectorAll(".attendance-kpi > strong").forEach((node, index) => {
                    const value = Number(node.textContent.replace(/\D/g, ""));
                    if (Number.isNaN(before[index]) || before[index] === undefined || value === before[index]) return;
                    node.classList.add(value > before[index] ? "is-rolling-up" : "is-rolling-down");
                    node.addEventListener("animationend", () => node.classList.remove("is-rolling-up", "is-rolling-down"), { once: true });
                });
            }
        } catch { /* sin conexión: se reintenta en la próxima vuelta */ } finally {
            running = false;
        }
    };
    window.setInterval(refresh, CHECK_MS);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
