/* Portería sin conexión · pantalla para registrar salidas y entradas sin internet. */
(() => {
    const offline = window.FuturoOffline;
    if (!offline || !offline.isShell) return;
    // Si la pantalla quedó dentro del diálogo de Portería, se abre en la ventana completa.
    if (window.self !== window.top) {
        window.top.location.assign(window.location.pathname === "/" ? offline.SHELL_URL : window.location.pathname);
        return;
    }

    const $ = (selector, root = document) => root.querySelector(selector);
    const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
    // Ícono de Tabler "login" (el mismo que el botón de entrada de Portería).
    const ENTRY_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 8v-2a2 2 0 0 0 -2 -2h-7a2 2 0 0 0 -2 2v12a2 2 0 0 0 2 2h7a2 2 0 0 0 2 -2v-2" /><path d="M21 12h-13l3 -3" /><path d="M11 15l-3 -3" /></svg>';
    const el = (tag, props = {}, children = []) => {
        const node = document.createElement(tag);
        Object.entries(props).forEach(([key, value]) => {
            if (value === undefined || value === null || value === false) return;
            if (key === "text") node.textContent = value;
            else if (key === "className") node.className = value;
            else if (key.startsWith("data-") || key === "type" || key === "role" || key === "aria-label") node.setAttribute(key, value === true ? "" : value);
            else node[key] = value;
        });
        (Array.isArray(children) ? children : [children]).forEach((child) => {
            if (child !== null && child !== undefined && child !== false) node.append(child);
        });
        return node;
    };

    const ui = {
        status: $("[data-offline-status]"),
        subtitle: $("[data-offline-subtitle]"),
        flash: $("[data-offline-flash]"),
        route: $("[data-offline-route]"),
        back: $("[data-offline-back]"),
        openDeparture: $("[data-offline-open-departure]"),
        noData: $("[data-offline-no-data]"),
        queueSection: $("[data-offline-queue-section]"),
        queue: $("[data-offline-queue]"),
        outsideSection: $("[data-offline-outside-section]"),
        outside: $("[data-offline-outside]"),
        dialog: $("[data-offline-dialog]"),
        form: $("[data-offline-form]"),
    };
    const form = ui.form;
    const field = (name) => form.elements.namedItem(name);
    const timeZone = "America/Argentina/Buenos_Aires";
    const formatTime = (iso) => {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) return "";
        const today = new Date(offline.now()).toLocaleDateString("es-AR", { timeZone });
        const day = date.toLocaleDateString("es-AR", { timeZone });
        const time = date.toLocaleTimeString("es-AR", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
        return day === today ? time : `${date.toLocaleDateString("es-AR", { timeZone, day: "2-digit", month: "2-digit" })} ${time}`;
    };
    const matchKey = (value) => String(value || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
    const remitsOf = (text) => [...new Set(String(text || "").split(/[\s,;]+/).map((value) => value.trim().toUpperCase()).filter(Boolean))];

    /* ---------- Estado: datos guardados + lo cargado en este equipo ---------- */

    const vehicleById = (snapshot, id) => snapshot?.vehicles.find((vehicle) => String(vehicle.id) === String(id));
    const nameById = (list, id) => list?.find((entry) => String(entry.id) === String(id))?.name || "";

    const computeState = (snapshot, queue, { exclude } = {}) => {
        const outside = (snapshot?.open || []).map((movement) => ({ ...movement, key: `m${movement.pk}`, local: false }));
        const km = new Map((snapshot?.vehicles || []).map((vehicle) => [String(vehicle.id), vehicle.current_km]));
        for (const item of queue) {
            if (item.id === exclude) continue;
            const fields = item.fields || {};
            if (item.kind === "departure") {
                const vehicle = vehicleById(snapshot, fields.vehicle);
                outside.push({
                    key: `q${item.id}`,
                    departure_ref: item.id,
                    vehicle_id: Number(fields.vehicle),
                    driver_name: fields.driver_custom || nameById(snapshot?.drivers, fields.driver_choice),
                    destination: fields.destination_custom || nameById(snapshot?.worksites, fields.worksite_choice),
                    departure_at: item.occurred_at,
                    departure_km: fields.departure_km ? Number(fields.departure_km) : null,
                    remittances: Array.isArray(fields.remittances) ? fields.remittances : remitsOf(fields.remittances),
                    has_trash: Boolean(fields.has_trash),
                    notes: fields.notes || "",
                    local: true,
                    status: item.status,
                });
                if (vehicle?.odometer && fields.departure_km) km.set(String(vehicle.id), Number(fields.departure_km));
            } else {
                const sentPk = item.departure_ref ? offline.sentRefs()[item.departure_ref] : null;
                const index = outside.findIndex((movement) => (item.movement_pk && movement.pk === item.movement_pk)
                    || (item.departure_ref && movement.departure_ref === item.departure_ref)
                    || (sentPk && movement.pk === sentPk));
                const movement = index >= 0 ? outside[index] : null;
                if (index >= 0) outside.splice(index, 1);
                const vehicle = movement ? vehicleById(snapshot, movement.vehicle_id) : null;
                if (vehicle?.odometer && fields.return_km) km.set(String(vehicle.id), Number(fields.return_km));
            }
        }
        return { outside, km };
    };

    /* ---------- Pantalla ---------- */

    let flashTimer = 0;
    const flash = (text) => {
        if (!text) return;
        ui.flash.textContent = text;
        ui.flash.hidden = false;
        window.clearTimeout(flashTimer);
        flashTimer = window.setTimeout(() => { ui.flash.hidden = true; }, 8000);
    };

    const statusLabel = (item) => {
        if (item.status === "sending") return ["Enviando…", "info"];
        if (item.status === "error") return ["Con problema", "danger"];
        return [offline.reachable() ? "Por enviar" : "Esperando conexión", "warning"];
    };

    const renderQueue = (snapshot, queue) => {
        ui.queueSection.hidden = !queue.length;
        ui.queue.replaceChildren(...queue.map((item) => {
            const [label, tone] = statusLabel(item);
            const blocked = item.departure_ref && queue.some((entry) => entry.id === item.departure_ref && entry.status === "error");
            const title = `${item.kind === "entry" ? "Entrada" : "Salida"} · ${item.label || "Vehículo"}`;
            const actions = item.status === "error" ? el("div", { className: "offline-queue-actions" }, [
                el("button", { className: "button small", type: "button", text: "Corregir", "data-action": "edit", "data-id": item.id }),
                el("button", { className: "button small", type: "button", text: "Reintentar", "data-action": "retry", "data-id": item.id }),
                el("button", { className: "button small danger-outline", type: "button", text: "Descartar", "data-action": "discard", "data-id": item.id }),
            ]) : null;
            return el("li", { className: `offline-queue-item is-${item.status}` }, [
                el("div", { className: "offline-queue-main" }, [
                    el("strong", { text: title }),
                    el("span", { className: "muted", text: `Cargada ${formatTime(item.occurred_at)}${item.device ? ` · ${item.device}` : ""}` }),
                    item.status === "error" ? el("ul", { className: "offline-queue-errors" }, (item.errors || []).map((error) => el("li", { text: error }))) : null,
                    blocked ? el("span", { className: "muted", text: "Se envía cuando se resuelva la salida de este viaje." }) : null,
                ]),
                el("span", { className: `status ${tone}`, text: label }),
                actions,
            ]);
        }));
    };

    const renderOutside = (snapshot, outside) => {
        if (!snapshot) { ui.outsideSection.hidden = true; return; }
        ui.outsideSection.hidden = false;
        if (!outside.length) {
            ui.outside.replaceChildren(el("div", { className: "empty" }, [
                el("p", { className: "empty-title", text: "Toda la flota está en la base" }),
                el("p", { text: "Las salidas que registres aparecen acá para cargarles la entrada." }),
            ]));
            return;
        }
        const canReturn = snapshot.user?.can_return !== false;
        ui.outside.replaceChildren(el("ul", { className: "offline-outside-list", "aria-label": "Vehículos de la flota afuera" }, outside.map((movement) => {
            const vehicle = vehicleById(snapshot, movement.vehicle_id);
            const detail = [movement.driver_name, movement.destination].filter(Boolean).join(" → ");
            return el("li", { className: "offline-outside-row" }, [
                el("div", { className: "offline-outside-main" }, [
                    el("p", { className: "offline-outside-name" }, [
                        el("strong", { text: vehicle?.label || "Vehículo" }),
                        movement.local ? el("span", { className: "offline-tag", text: "Sin enviar" }) : null,
                        movement.has_trash ? el("span", { className: "trash-tag", text: "Basura" }) : null,
                    ]),
                    detail ? el("p", { className: "offline-outside-detail", text: detail }) : null,
                    (movement.remittances || []).length ? el("p", { className: "offline-outside-remits" }, movement.remittances.map((number) => el("span", { className: "tag", text: number }))) : null,
                ]),
                el("p", { className: "offline-outside-time", text: `Salió ${formatTime(movement.departure_at)}${movement.departure_km != null ? ` · KM ${Number(movement.departure_km).toLocaleString("es-AR")}` : ""}` }),
                canReturn ? el("button", { className: "button small outside-action-button outside-edit", type: "button", title: "Registrar entrada", "aria-label": `Registrar entrada de ${vehicle?.label || "este vehículo"}`, innerHTML: ENTRY_ICON, "data-action": "entry", "data-key": movement.key }) : null,
            ]);
        })));
    };

    const render = () => {
        const snapshot = offline.getSnapshot();
        const queue = offline.getQueue();
        const online = offline.reachable();
        const { outside } = computeState(snapshot, queue);
        const errors = queue.filter((item) => item.status === "error").length;
        let status = online ? "Con conexión" : "Sin conexión";
        let tone = online ? "online" : "offline";
        if (online && offline.state.loginNeeded) { status = "Iniciá sesión para enviar"; tone = "login"; }
        ui.status.textContent = status;
        ui.status.dataset.tone = tone;
        if (!online) {
            ui.subtitle.textContent = "Lo que registres se guarda en este equipo y se envía solo cuando vuelva internet.";
        } else if (offline.state.loginNeeded && queue.length) {
            ui.subtitle.textContent = "Volvió internet. Iniciá sesión para enviar lo que quedó guardado en este equipo.";
        } else if (queue.length - errors > 0) {
            ui.subtitle.textContent = "Volvió internet. Enviando lo que quedó guardado en este equipo…";
        } else if (errors) {
            ui.subtitle.textContent = "Hay registros con problema. Corregilos o descartalos para terminar.";
        } else if (offline.state.loginNeeded) {
            ui.subtitle.textContent = "Hay conexión. Iniciá sesión para volver a Portería.";
        } else {
            ui.subtitle.textContent = "Hay conexión y no queda nada pendiente en este equipo.";
        }
        ui.back.hidden = !online;
        ui.back.textContent = offline.state.loginNeeded ? "Iniciar sesión" : "Volver a Portería";
        ui.back.href = offline.state.loginNeeded ? "/ingresar/" : "/";
        ui.noData.hidden = Boolean(snapshot);
        ui.openDeparture.hidden = !snapshot || snapshot.user?.can_depart === false;
        renderQueue(snapshot, queue);
        renderOutside(snapshot, outside);
    };

    /* ---------- Formulario ---------- */

    let editing = null; // { kind, itemId, movement }

    const setOptions = (select, items, placeholder, selected) => {
        select.replaceChildren(el("option", { value: "", text: placeholder }), ...items.map((item) => {
            const option = el("option", { value: String(item.id), text: item.label || item.name });
            if (String(item.id) === String(selected ?? "")) option.selected = true;
            return option;
        }));
    };

    const showError = (text) => {
        const box = $("[data-offline-form-error]");
        box.textContent = text;
        box.hidden = !text;
    };

    const currentVehicle = () => {
        const snapshot = offline.getSnapshot();
        if (editing.kind === "entry") return vehicleById(snapshot, editing.movement.vehicle_id);
        return vehicleById(snapshot, field("vehicle").value);
    };

    const lastKm = () => {
        const snapshot = offline.getSnapshot();
        const vehicle = currentVehicle();
        if (!vehicle) return null;
        const { km } = computeState(snapshot, offline.getQueue(), { exclude: editing.itemId });
        const value = km.get(String(vehicle.id));
        if (value != null) return Number(value);
        return editing.kind === "entry" && editing.movement.departure_km != null ? Number(editing.movement.departure_km) : null;
    };

    const tollMatch = () => {
        if (editing.kind !== "departure") return "";
        const snapshot = offline.getSnapshot();
        const vehicle = currentVehicle();
        const rules = (vehicle && snapshot.toll_rules?.[String(vehicle.id)]) || [];
        const destination = field("destination_custom").value.trim() || nameById(snapshot.worksites, field("worksite_choice").value);
        const lines = destination.split(/\n/).map(matchKey).filter(Boolean);
        return rules.find((name) => lines.includes(matchKey(name))) || "";
    };

    const updateKmField = () => {
        const vehicle = currentVehicle();
        const kmField = $("[data-offline-km-field]");
        const label = $("[data-offline-km-label]");
        const help = $("[data-offline-km-help]");
        const show = Boolean(vehicle?.tracks_mileage) && !(editing.kind === "departure" && vehicle.estimated);
        kmField.hidden = !show;
        if (!show) return;
        const last = lastKm();
        if (vehicle.estimated) {
            label.textContent = "KM recorridos estimados";
            help.textContent = "Escribí el recorrido estimado del viaje.";
        } else {
            label.textContent = editing.kind === "entry" ? "KM de entrada" : "KM de salida";
            help.textContent = last != null ? `Último KM registrado: ${last.toLocaleString("es-AR")}` : "Este vehículo controla kilometraje.";
        }
    };

    const updateToll = () => {
        const match = tollMatch();
        $("[data-offline-toll-field]").hidden = !match;
        $("[data-offline-toll-help]").textContent = match ? `En la obra ${match} esta patente paga peaje.` : "";
    };

    const resetConfirm = () => {
        $("[data-offline-km-confirm]").hidden = true;
        field("confirm_mileage").checked = false;
    };

    const openForm = (kind, { item = null, movement = null } = {}) => {
        const snapshot = offline.getSnapshot();
        if (!snapshot) return;
        editing = { kind, itemId: item?.id || null, movement };
        form.reset();
        showError("");
        resetConfirm();
        const fields = item?.fields || {};
        $$("[data-for='departure']", form).forEach((node) => { node.hidden = kind !== "departure"; });
        $("[data-offline-form-title]").textContent = kind === "departure" ? "Registrar salida" : "Registrar entrada";
        $("[data-offline-submit]").textContent = kind === "departure" ? "Guardar salida" : "Guardar entrada";
        const subtitle = $("[data-offline-form-subtitle]");
        if (kind === "departure") {
            subtitle.hidden = true;
            const { outside } = computeState(snapshot, offline.getQueue(), { exclude: editing.itemId });
            const busy = new Set(outside.map((entry) => String(entry.vehicle_id)));
            const available = snapshot.vehicles.filter((vehicle) => vehicle.active && (!busy.has(String(vehicle.id)) || String(vehicle.id) === String(fields.vehicle)));
            setOptions(field("vehicle"), available, "Elegir vehículo", fields.vehicle);
            setOptions(field("driver_choice"), snapshot.drivers, "Elegir chofer habitual", fields.driver_choice);
            setOptions(field("worksite_choice"), snapshot.worksites, "Elegir obra habitual", fields.worksite_choice);
            field("driver_custom").value = fields.driver_custom || "";
            field("destination_custom").value = fields.destination_custom || "";
            field("km").value = fields.departure_km || "";
            field("toll_load").value = fields.toll_load || "";
        } else {
            const vehicle = vehicleById(snapshot, movement.vehicle_id);
            subtitle.hidden = false;
            subtitle.textContent = [vehicle?.label, [movement.driver_name, movement.destination].filter(Boolean).join(" → "), `salió ${formatTime(movement.departure_at)}`].filter(Boolean).join(" · ");
            field("km").value = fields.return_km || "";
        }
        const remits = item ? (Array.isArray(fields.remittances) ? fields.remittances : remitsOf(fields.remittances)) : (movement?.remittances || []);
        field("remittances").value = remits.join(" ");
        field("has_trash").checked = item ? Boolean(fields.has_trash) : Boolean(movement?.has_trash);
        field("notes").value = item ? (fields.notes || "") : (movement?.notes || "");
        updateKmField();
        updateToll();
        if (typeof ui.dialog.showModal === "function") ui.dialog.showModal(); else ui.dialog.setAttribute("open", "");
        (kind === "departure" ? field("vehicle") : field("km")).focus();
    };

    const closeForm = () => {
        if (ui.dialog.open) ui.dialog.close();
        editing = null;
    };

    const validate = () => {
        const snapshot = offline.getSnapshot();
        const vehicle = currentVehicle();
        if (editing.kind === "departure") {
            if (!vehicle) return { error: "Elegí el vehículo.", focus: field("vehicle") };
            if (!field("driver_choice").value && !field("driver_custom").value.trim()) return { error: "Elegí o escribí el chofer.", focus: field("driver_choice") };
        }
        const remits = remitsOf(field("remittances").value);
        if (remits.length > 10) return { error: "Se permiten como máximo 10 remitos.", focus: field("remittances") };
        if (remits.some((number) => number.length > 80)) return { error: "Cada remito admite hasta 80 caracteres.", focus: field("remittances") };
        const kmVisible = !$("[data-offline-km-field]").hidden;
        const rawKm = field("km").value.trim();
        let km = null;
        if (kmVisible) {
            if (!/^\d+$/.test(rawKm)) {
                return { error: vehicle.estimated ? "Escribí los KM recorridos estimados." : "Este vehículo controla KM. Escribí el kilometraje.", focus: field("km") };
            }
            km = Number(rawKm);
            if (vehicle.odometer) {
                const last = lastKm();
                if (last != null && km < last) return { error: `El KM nuevo (${km}) no puede ser menor al último registrado (${last}).`, focus: field("km") };
                const delta = snapshot.mileage_warning_delta || 2000;
                if (last != null && km > last + delta && !field("confirm_mileage").checked) {
                    $("[data-offline-km-confirm-text]").textContent = `El KM ingresado (${km}) supera en más de ${delta} km al último registrado (${last}). Revisá el dato y confirmalo.`;
                    $("[data-offline-km-confirm]").hidden = false;
                    return { error: "Confirmá el salto de kilometraje para guardar.", focus: field("confirm_mileage") };
                }
            }
        }
        if (editing.kind === "departure" && tollMatch() && !field("toll_load").value.trim()) {
            return { error: "Completá la carga del peaje para registrar esta salida.", focus: field("toll_load") };
        }
        return { remits, km };
    };

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (!editing) return;
        const result = validate();
        if (result.error) {
            showError(result.error);
            result.focus?.focus();
            return;
        }
        const snapshot = offline.getSnapshot();
        const vehicle = currentVehicle();
        const previous = editing.itemId ? offline.getQueue().find((entry) => entry.id === editing.itemId) : null;
        const common = {
            remittances: result.remits,
            has_trash: field("has_trash").checked,
            notes: field("notes").value.trim(),
        };
        if (field("confirm_mileage").checked) common.confirm_mileage = "1";
        let fields;
        if (editing.kind === "departure") {
            fields = {
                ...common,
                vehicle: field("vehicle").value,
                driver_choice: field("driver_custom").value.trim() ? "" : field("driver_choice").value,
                driver_custom: field("driver_custom").value.trim(),
                worksite_choice: field("destination_custom").value.trim() ? "" : field("worksite_choice").value,
                destination_custom: field("destination_custom").value.trim(),
                departure_km: result.km != null ? String(result.km) : "",
                toll_load: tollMatch() ? field("toll_load").value.trim() : "",
            };
        } else {
            fields = { ...common, return_km: result.km != null ? String(result.km) : "" };
        }
        const item = {
            ...(previous || {}),
            id: previous?.id || offline.uuid(),
            kind: editing.kind,
            occurred_at: previous?.occurred_at || new Date(offline.now()).toISOString(),
            offline: previous ? previous.offline : !offline.reachable(),
            device: previous?.device || offline.deviceLabel(),
            user_name: previous?.user_name || snapshot.user?.name || "",
            label: vehicle?.label || "Vehículo",
            fields,
            status: "pending",
            retry: Boolean(previous),
            errors: [],
            created: previous?.created || Date.now(),
        };
        if (editing.kind === "entry") {
            if (editing.movement.pk) item.movement_pk = editing.movement.pk;
            if (editing.movement.departure_ref) item.departure_ref = editing.movement.departure_ref;
        }
        if (!offline.addItem(item)) {
            showError("No se pudo guardar en este equipo: el navegador no tiene espacio o lo bloquea.");
            return;
        }
        const what = editing.kind === "departure" ? "Salida" : "Entrada";
        closeForm();
        flash(offline.reachable() ? `${what} de ${item.label} guardada. Enviando…` : `${what} de ${item.label} guardada en este equipo. Se envía sola cuando vuelva internet.`);
        render();
        offline.sync();
    });

    ["vehicle", "worksite_choice", "destination_custom"].forEach((name) => {
        field(name).addEventListener(name === "destination_custom" ? "input" : "change", () => {
            if (name === "vehicle") { updateKmField(); resetConfirm(); }
            updateToll();
        });
    });
    field("km").addEventListener("input", resetConfirm);
    $("[data-offline-cancel]").addEventListener("click", closeForm);
    ui.dialog.addEventListener("close", () => { editing = null; });

    /* ---------- Acciones ---------- */

    ui.openDeparture.addEventListener("click", () => openForm("departure"));
    $("[data-offline-sync-now]").addEventListener("click", () => {
        offline.getQueue().filter((item) => item.status === "error").forEach((item) => offline.updateItem(item.id, { retry: true }));
        offline.sync();
    });
    document.addEventListener("click", (event) => {
        const button = event.target.closest?.("button[data-action]");
        if (!button) return;
        const snapshot = offline.getSnapshot();
        const queue = offline.getQueue();
        const item = queue.find((entry) => entry.id === button.dataset.id);
        switch (button.dataset.action) {
        case "entry": {
            const movement = computeState(snapshot, queue).outside.find((entry) => entry.key === button.dataset.key);
            if (movement) openForm("entry", { movement });
            break;
        }
        case "edit": {
            if (!item) break;
            if (item.kind === "departure") { openForm("departure", { item }); break; }
            const { outside } = computeState(snapshot, queue, { exclude: item.id });
            const movement = outside.find((entry) => (item.movement_pk && entry.pk === item.movement_pk) || (item.departure_ref && entry.departure_ref === item.departure_ref))
                || { pk: item.movement_pk, departure_ref: item.departure_ref, vehicle_id: null, remittances: [] };
            openForm("entry", { item, movement });
            break;
        }
        case "retry":
            if (item) { offline.updateItem(item.id, { status: "pending", retry: true }); offline.sync(); }
            break;
        case "discard":
            if (item && window.confirm(`¿Descartar ${item.kind === "entry" ? "la entrada" : "la salida"} de ${item.label}? Lo cargado se pierde y hay que registrarlo de nuevo.`)) {
                offline.discardItem(item.id);
            }
            break;
        default:
        }
    });

    let announcedSync = 0;
    window.addEventListener("futuro-offline:change", (event) => {
        const { lastSent, lastSyncAt, syncing } = event.detail || {};
        if (!syncing && lastSent && lastSyncAt !== announcedSync) {
            announcedSync = lastSyncAt;
            flash(lastSent === 1 ? "Listo: se envió 1 registro al sistema." : `Listo: se enviaron ${lastSent} registros al sistema.`);
        }
        render();
    });
    window.addEventListener("online", render);
    window.addEventListener("offline", render);

    /* ---------- Arranque ---------- */

    flash(offline.takeFlash());
    const path = window.location.pathname;
    const entryMatch = path.match(/^\/entradas\/(\d+)\/cerrar\/$/);
    ui.route.hidden = path === offline.SHELL_URL || path === "/" || path === "/salidas/nueva/" || path === "/entradas/" || Boolean(entryMatch) || !ui.flash.hidden;
    if (path !== offline.SHELL_URL) window.history.replaceState(null, "", offline.SHELL_URL + (ui.route.hidden ? "" : "?pantalla=" + encodeURIComponent(path)));
    render();
    const snapshot = offline.getSnapshot();
    if (snapshot && ui.flash.hidden) {
        if (path === "/salidas/nueva/" && snapshot.user?.can_depart !== false) openForm("departure");
        if (entryMatch) {
            const movement = computeState(snapshot, offline.getQueue()).outside.find((entry) => String(entry.pk) === entryMatch[1]);
            if (movement) openForm("entry", { movement });
        }
    }
    if (navigator.onLine) offline.sync();
    // Comprueba si el servidor responde de verdad: la PC puede tener red y no tener internet.
    const probe = () => { if (navigator.onLine && !offline.state.syncing) offline.refreshSnapshot({ force: true }).then(render); };
    probe();
    window.setInterval(() => { if (offline.state.unreachable) probe(); }, 20 * 1000);
})();
