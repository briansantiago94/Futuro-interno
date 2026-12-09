// Extraído de la plantilla para cumplir la CSP (script-src 'self').
(() => {
    const tollCheck = document.getElementById("id_is_toll");
    const tollLoad = document.querySelector("[data-toll-load-field]");
    if (!tollCheck || !tollLoad) return;
    const rules = JSON.parse(document.getElementById("edit-toll-rules").textContent);
    const vehicle = document.getElementById("id_vehicle");
    const destination = document.getElementById("id_destination");
    const load = document.getElementById("id_toll_load");
    const key = value => value.trim().replace(/\s+/g, " ").toLocaleLowerCase();
    const update = () => { tollLoad.hidden = !tollCheck.checked && !tollLoad.querySelector(".errorlist"); load.required = tollCheck.checked; };
    const routeChanged = () => {
        let values;
        try { values = destination.value.startsWith("[") ? JSON.parse(destination.value) : destination.value.split(/\r?\n/); }
        catch { values = []; }
        const keys = values.map(key);
        tollCheck.checked = (rules[vehicle.value] || []).some(name => keys.includes(key(name)));
        if (!tollCheck.checked) load.value = "";
        update();
    };
    vehicle.addEventListener("change", routeChanged);
    destination.addEventListener("change", routeChanged);
    tollCheck.addEventListener("change", update);
    update();
})();
