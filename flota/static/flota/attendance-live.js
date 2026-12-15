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
    window.setInterval(refresh, 20 * 1000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
