// Extraído de la plantilla para cumplir la CSP (script-src 'self').
(() => {
    const toll = document.getElementById("id_is_toll");
    const load = document.querySelector("[data-toll-load-field]");
    if (!toll || !load) return;
    const update = () => { load.hidden = !toll.checked && !load.querySelector(".errorlist"); };
    toll.addEventListener("change", update);
    update();
})();
