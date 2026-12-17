/* Movimiento de la interfaz: progreso de carga y de lectura, volver arriba,
 * aparición al desplazarse y números que cuentan. Todo respeta "reducir movimiento". */
(() => {
    const doc = document;
    const root = doc.documentElement;
    const main = doc.querySelector("main.page");
    // Dentro de un formulario abierto en diálogo (iframe) no hace falta nada de esto.
    if (!main || window.self !== window.top) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const header = doc.querySelector(".app-header");

    /* Barra superior: avanza mientras se abre otra pantalla o se actualiza una lista. */
    const route = doc.createElement("div");
    route.className = "route-progress";
    route.setAttribute("aria-hidden", "true");
    doc.body.append(route);
    const startRoute = () => { route.classList.remove("is-done"); route.classList.add("is-active"); };
    const finishRoute = () => {
        if (!route.classList.contains("is-active")) return;
        route.classList.add("is-done");
        window.setTimeout(() => route.classList.remove("is-active", "is-done"), 360);
    };
    doc.addEventListener("click", (event) => {
        const link = event.target.closest?.("a[href]");
        if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        if (link.target && link.target !== "_self") return;
        if (link.hasAttribute("download") || link.closest("[data-dialog-close]")) return;
        const url = new URL(link.href, window.location.href);
        if (url.origin !== window.location.origin || (url.pathname === window.location.pathname && url.search === window.location.search)) return;
        // Las altas y ediciones se abren en un diálogo: su propia carga ya se muestra ahí.
        window.setTimeout(() => { if (!doc.querySelector("dialog[open]")) startRoute(); }, 0);
    });
    doc.addEventListener("submit", (event) => {
        window.setTimeout(() => { if (!event.defaultPrevented) startRoute(); }, 0);
    });
    let liveUpdating = false;
    new MutationObserver(() => {
        const now = main.classList.contains("is-live-updating");
        if (now === liveUpdating) return;
        liveUpdating = now;
        if (now) startRoute(); else finishRoute();
    }).observe(main, { attributes: true, attributeFilter: ["class"] });
    window.addEventListener("pageshow", () => route.classList.remove("is-active", "is-done"));
    doc.addEventListener("app:content-updated", finishRoute);

    /* Progreso de lectura, cabecera "despegada" y botón para volver arriba. */
    const reading = doc.createElement("div");
    reading.className = "scroll-progress";
    reading.setAttribute("aria-hidden", "true");
    const top = doc.createElement("button");
    top.type = "button";
    top.className = "back-to-top";
    top.setAttribute("aria-label", "Volver arriba");
    top.title = "Volver arriba";
    top.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/></svg>';
    doc.body.append(reading, top);
    top.addEventListener("click", () => {
        window.scrollTo({ top: 0, behavior: reduced.matches ? "auto" : "smooth" });
        main.focus({ preventScroll: true });
    });
    let frame = 0;
    const onScroll = () => {
        frame = 0;
        const max = root.scrollHeight - window.innerHeight;
        const y = window.scrollY;
        reading.style.transform = `scaleX(${max > 40 ? Math.min(1, y / max) : 0})`;
        top.classList.toggle("is-visible", y > 400);
        // Si hay una barra fija abajo (acciones de Portería en el celular), el botón queda encima.
        const dock = doc.querySelector(".gate-dock");
        const dockTop = dock && getComputedStyle(dock).position === "fixed" ? dock.getBoundingClientRect().top : window.innerHeight;
        top.style.setProperty("--dock-offset", `${Math.max(0, Math.round(window.innerHeight - dockTop))}px`);
        header?.classList.toggle("is-scrolled", y > 4);
    };
    const queue = () => { if (!frame) frame = window.requestAnimationFrame(onScroll); };
    window.addEventListener("scroll", queue, { passive: true });
    window.addEventListener("resize", queue, { passive: true });
    if ("ResizeObserver" in window) new ResizeObserver(queue).observe(doc.body);
    onScroll();

    if (reduced.matches || !("IntersectionObserver" in window)) return;

    /* Aparición al desplazarse: sólo lo que al abrir la pantalla quedó fuera de la vista, una vez. */
    const revealTargets = () => [
        ...main.children,
        ...main.querySelectorAll(":scope > * > :is(.panel-grid, .metrics, .attendance-kpis) > *, :scope > :is(.panel-grid, .metrics) > *"),
    ];
    const revealer = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            entry.target.classList.add("is-revealed");
            revealer.unobserve(entry.target);
        });
    // threshold 0: aparece apenas asoma. Con un porcentaje, una lista más alta que varias
    // pantallas (Personal en el celular) nunca llegaba a verse en esa proporción y quedaba invisible.
    }, { threshold: 0, rootMargin: "0px 0px -6% 0px" });
    const fold = window.innerHeight;
    const siblingsIndex = new Map();
    revealTargets().forEach((node) => {
        if (node.getBoundingClientRect().top < fold || node.matches("script, template, [hidden]")) return;
        const parent = node.parentElement;
        const index = siblingsIndex.get(parent) || 0;
        siblingsIndex.set(parent, index + 1);
        // Los hermanos que entran juntos se escalonan 60 ms, con tope de 300 ms.
        node.style.setProperty("--reveal-delay", `${Math.min(index, 5) * 60}ms`);
        node.classList.add("reveal");
        revealer.observe(node);
    });

    /* Números que cuentan desde cero la primera vez que se ven. */
    const formatter = new Intl.NumberFormat("es-AR");
    const countUp = (node) => {
        const target = Number(node.dataset.countTo);
        const start = performance.now();
        const step = (now) => {
            const progress = Math.min(1, (now - start) / 1200);
            const eased = 1 - (1 - progress) ** 3;
            node.textContent = formatter.format(Math.round(target * eased));
            if (progress < 1) window.requestAnimationFrame(step);
            else node.textContent = node.dataset.countText;
        };
        window.requestAnimationFrame(step);
    };
    const counter = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            counter.unobserve(entry.target);
            countUp(entry.target);
        });
    }, { threshold: 0.3 });
    main.querySelectorAll(".metric > strong, .attendance-kpi > strong, .summary-strip strong").forEach((node) => {
        const text = node.textContent.trim();
        if (!/^\d{1,3}(\.\d{3})*$|^\d+$/.test(text)) return;
        const value = Number(text.replace(/\./g, ""));
        if (value < 2) return;
        node.dataset.countTo = String(value);
        node.dataset.countText = text;
        node.setAttribute("aria-label", text);
        node.textContent = "0";
        counter.observe(node);
    });
})();
