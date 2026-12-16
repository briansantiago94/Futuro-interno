/* Menú lateral que se adapta a cada usuario: lo que más usa sube.

   - Cada toque en un enlace del menú suma 1 a ese enlace, guardado en este equipo
     y separado por usuario.
   - Los usos pierden la mitad de su peso cada 14 días: el orden sigue lo que se
     usa ahora, no lo de hace meses.
   - Un módulo empieza a reordenarse recién con 5 usos; antes queda el orden de
     base.html, armado con los datos de uso de toda la empresa.
   - Sólo se reordena al cargar la página, nunca mientras se mira el menú.
   - Portería queda siempre primera. */
(() => {
    "use strict";
    const HALF_LIFE_DAYS = 14;
    const MIN_MODULE_USES = 5;
    const DAY = 86400000;

    const decayed = (entry, now) => {
        if (!entry) return 0;
        const days = Math.max(0, (now - entry.t) / DAY);
        return entry.s * Math.pow(0.5, days / HALF_LIFE_DAYS);
    };

    // Ordena de mayor a menor puntaje; con empate (o sin datos) respeta el orden de base.
    const rank = (items, scoreOf) => items
        .map((item, index) => ({ item, index, score: scoreOf(item) }))
        .sort((a, b) => (b.score - a.score) || (a.index - b.index))
        .map((entry) => entry.item);

    const api = { decayed, rank, HALF_LIFE_DAYS, MIN_MODULE_USES };
    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
        return;
    }

    const nav = document.querySelector("[data-nav][data-nav-user]");
    if (!nav || !nav.dataset.navUser) return;
    const storageKey = `futuro-nav-uso:${nav.dataset.navUser}`;
    const read = () => {
        try { return JSON.parse(window.localStorage.getItem(storageKey) || "{}") || {}; } catch { return {}; }
    };
    const write = (data) => {
        try { window.localStorage.setItem(storageKey, JSON.stringify(data)); } catch { /* sin almacenamiento: queda el orden de base */ }
    };
    const keyOf = (link) => new URL(link.href, window.location.href).pathname + new URL(link.href, window.location.href).search;

    const now = Date.now();
    const usage = read();
    const linkScore = (link) => decayed(usage[keyOf(link)], now);

    const modules = [...nav.querySelectorAll(":scope > .sidebar-module")];
    const moduleScore = new Map();
    modules.forEach((module) => {
        const box = module.querySelector(".module-links");
        if (!box) return;
        const links = [...box.querySelectorAll(":scope > a.nav-link")];
        const total = links.reduce((sum, link) => sum + linkScore(link), 0);
        moduleScore.set(module, total);
        if (total < MIN_MODULE_USES) return;
        rank(links, linkScore).forEach((link) => box.appendChild(link));
    });
    // Módulos: sólo si alguno ya tiene uso suficiente.
    if ([...moduleScore.values()].some((score) => score >= MIN_MODULE_USES)) {
        const anchor = nav.querySelector(":scope > .nav-home");
        const ordered = rank(modules, (module) => moduleScore.get(module) || 0);
        let after = anchor;
        ordered.forEach((module) => {
            if (after) after.after(module); else nav.prepend(module);
            after = module;
        });
    }

    nav.addEventListener("click", (event) => {
        const link = event.target.closest("a.nav-link");
        if (!link || !nav.contains(link) || link.classList.contains("nav-home")) return;
        const key = keyOf(link);
        const data = read();
        const at = Date.now();
        data[key] = { s: decayed(data[key], at) + 1, t: at };
        write(data);
    });
})();
