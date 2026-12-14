/* Portería sin conexión · cola de registros del equipo y envío al volver internet.
 *
 *   localStorage  futuro.offline.queue.v1     registros pendientes (en orden)
 *                 futuro.offline.snapshot.v1  vehículos, choferes, obras y viajes afuera
 *                 futuro.offline.draft.v1     último formulario enviado, por si la red se corta en el envío
 *
 * Cada registro lleva un código único: si un envío se repite, el servidor no lo duplica.
 */
(() => {
    // La app de escritorio que muestra la web usa este modo igual que el navegador; la antigua
    // (con base propia en la PC) no lo necesita.
    const desktopWeb = Boolean(window.desktopApp && window.desktopApp.mode === "web");
    if (window.FuturoOffline || (!desktopWeb && (window.desktopApp || /Electron/i.test(navigator.userAgent)))) return;
    const KEYS = {
        queue: "futuro.offline.queue.v1",
        snapshot: "futuro.offline.snapshot.v1",
        offset: "futuro.offline.offset.v1",
        device: "futuro.offline.device.v1",
        draft: "futuro.offline.draft.v1",
        flash: "futuro.offline.flash.v1",
        refs: "futuro.offline.refs.v1",
    };
    const SNAPSHOT_URL = "/api/porteria/sin-conexion/datos";
    const SUBMIT_URL = "/api/porteria/sin-conexion/enviar";
    const SHELL_URL = "/sin-conexion/";
    const SNAPSHOT_TTL_MS = 60 * 1000;
    const DRAFT_TTL_MS = 3 * 60 * 1000;
    const isTop = window.self === window.top;
    const page = document.body?.dataset.page || "";
    const isShell = page === "offline_shell";
    // unreachable: la PC tiene red pero el servidor no responde (por ejemplo, se cortó internet del router).
    const state = { syncing: false, loginNeeded: false, unreachable: false, lastSyncAt: 0, lastSent: 0 };

    const read = (key, fallback = null) => {
        try {
            const raw = window.localStorage.getItem(key);
            return raw ? JSON.parse(raw) : fallback;
        } catch { return fallback; }
    };
    const write = (key, value) => {
        try { window.localStorage.setItem(key, JSON.stringify(value)); return true; } catch { return false; }
    };
    const remove = (key) => { try { window.localStorage.removeItem(key); } catch { /* sin almacenamiento */ } };

    const uuid = () => {
        if (window.crypto?.randomUUID) return window.crypto.randomUUID();
        const bytes = window.crypto.getRandomValues(new Uint8Array(16));
        bytes[6] = (bytes[6] & 0x0f) | 0x40;
        bytes[8] = (bytes[8] & 0x3f) | 0x80;
        const hex = [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
        return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
    };
    // Hora del servidor: un equipo con el reloj desfasado no altera la hora de los registros.
    const now = () => Date.now() + (Number(read(KEYS.offset, 0)) || 0);
    const deviceLabel = () => {
        let label = read(KEYS.device);
        if (!label) {
            const agent = navigator.userAgent || "";
            const kind = /Android/i.test(agent) ? "Teléfono Android"
                : /iPhone|iPad|iPod/i.test(agent) ? "iPhone o iPad"
                : /Windows/i.test(agent) ? "PC Windows"
                : /Macintosh/i.test(agent) ? "Mac" : "Equipo";
            label = `${kind} ${uuid().slice(0, 4).toUpperCase()}`;
            write(KEYS.device, label);
        }
        return label;
    };

    const emit = () => window.dispatchEvent(new CustomEvent("futuro-offline:change", { detail: { ...state } }));
    const getQueue = () => {
        const queue = read(KEYS.queue, []);
        return Array.isArray(queue) ? queue : [];
    };
    const saveQueue = (queue) => {
        const saved = write(KEYS.queue, queue);
        emit();
        return saved;
    };
    const addItem = (item) => {
        const queue = getQueue();
        const existing = queue.findIndex((entry) => entry.id === item.id);
        if (existing >= 0) queue[existing] = { ...queue[existing], ...item };
        else queue.push(item);
        return saveQueue(queue);
    };
    const updateItem = (id, patch) => saveQueue(getQueue().map((item) => (item.id === id ? { ...item, ...patch } : item)));
    const removeItem = (id) => saveQueue(getQueue().filter((item) => item.id !== id));
    const getSnapshot = () => read(KEYS.snapshot);
    const counts = () => {
        const queue = getQueue();
        return {
            total: queue.length,
            errors: queue.filter((item) => item.status === "error").length,
            pending: queue.filter((item) => item.status !== "error").length,
        };
    };

    const setFlash = (text) => write(KEYS.flash, { text, at: Date.now() });
    const takeFlash = () => {
        const flash = read(KEYS.flash);
        remove(KEYS.flash);
        return flash && Date.now() - flash.at < 60 * 1000 ? flash.text : "";
    };

    const refreshSnapshot = async ({ force = false } = {}) => {
        const current = getSnapshot();
        if (!force && current?.fetched_at && Date.now() - current.fetched_at < SNAPSHOT_TTL_MS) return { ok: true, data: current };
        let response;
        const started = Date.now();
        try {
            response = await fetch(SNAPSHOT_URL, { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } });
        } catch {
            if (!state.unreachable) { state.unreachable = true; emit(); }
            return { ok: false, offline: true };
        }
        if (state.unreachable) { state.unreachable = false; emit(); }
        const type = response.headers.get("content-type") || "";
        if (response.status === 401 || response.status === 403 || response.redirected || !type.includes("application/json")) {
            state.loginNeeded = true;
            emit();
            return { ok: false, auth: true };
        }
        if (!response.ok) return { ok: false };
        const data = await response.json();
        const roundTrip = Date.now() - started;
        write(KEYS.offset, Math.round(data.server_time + roundTrip / 2 - Date.now()));
        data.fetched_at = Date.now();
        write(KEYS.snapshot, data);
        state.loginNeeded = false;
        emit();
        return { ok: true, data };
    };

    const payloadOf = (item) => {
        const { status, errors, retry, created, ...payload } = item;
        return payload;
    };

    const post = async (body, csrf) => fetch(SUBMIT_URL, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRFToken": csrf || "" },
        body: JSON.stringify(body),
    });

    // Salidas ya enviadas: código del equipo -> viaje del servidor.
    const sentRefs = () => read(KEYS.refs, {}) || {};
    const rememberRef = (id, movement) => {
        const refs = Object.entries(sentRefs()).slice(-49);
        write(KEYS.refs, Object.fromEntries([...refs, [id, movement]]));
    };

    // Lo enviado se refleja en los datos guardados aunque la conexión se corte enseguida.
    const applySent = (item, body) => {
        const snapshot = getSnapshot();
        if (!snapshot || !body?.movement) return;
        const fields = item.fields || {};
        if (item.kind === "departure") {
            rememberRef(item.id, body.movement);
            if (!snapshot.open.some((movement) => movement.pk === body.movement)) {
                snapshot.open.push({
                    pk: body.movement,
                    vehicle_id: Number(fields.vehicle),
                    driver_name: fields.driver_custom || snapshot.drivers.find((d) => String(d.id) === String(fields.driver_choice))?.name || "",
                    destination: fields.destination_custom || snapshot.worksites.find((w) => String(w.id) === String(fields.worksite_choice))?.name || "",
                    departure_at: item.occurred_at,
                    departure_km: fields.departure_km ? Number(fields.departure_km) : null,
                    remittances: Array.isArray(fields.remittances) ? fields.remittances : [],
                    has_trash: Boolean(fields.has_trash),
                    notes: fields.notes || "",
                });
            }
        } else {
            snapshot.open = snapshot.open.filter((movement) => movement.pk !== body.movement);
        }
        write(KEYS.snapshot, snapshot);
    };

    const sendOne = async (item, csrf) => {
        let response;
        const payload = payloadOf(item);
        if (payload.departure_ref && !payload.movement_pk && sentRefs()[payload.departure_ref]) {
            payload.movement_pk = sentRefs()[payload.departure_ref];
        }
        try {
            response = await post(payload, csrf);
        } catch {
            return "offline";
        }
        const type = response.headers.get("content-type") || "";
        const body = type.includes("application/json") ? await response.json().catch(() => ({})) : {};
        if (response.ok) {
            applySent(item, body);
            return "sent";
        }
        if (response.status === 401 || response.redirected) return "login";
        if (response.status === 403 && !type.includes("application/json")) return "csrf";
        if (response.status >= 500) return "retry";
        updateItem(item.id, { status: "error", retry: false, errors: body.errors || [`El servidor respondió ${response.status}.`] });
        return "error";
    };

    const runSync = async () => {
        if (state.syncing || !navigator.onLine) return;
        const waiting = getQueue().filter((item) => item.status !== "error" || item.retry);
        if (!waiting.length) return;
        state.syncing = true;
        emit();
        let sent = 0;
        try {
            const fresh = await refreshSnapshot({ force: true });
            if (!fresh.ok) return;
            let csrf = fresh.data.csrf;
            for (const queued of getQueue()) {
                const item = getQueue().find((entry) => entry.id === queued.id);
                if (!item || (item.status === "error" && !item.retry)) continue;
                // Una entrada de un viaje que salió sin conexión espera a que su salida se registre.
                if (item.departure_ref && getQueue().some((entry) => entry.id === item.departure_ref)) continue;
                updateItem(item.id, { status: "sending" });
                let result = await sendOne(item, csrf);
                if (result === "csrf") {
                    const again = await refreshSnapshot({ force: true });
                    csrf = again.data?.csrf || csrf;
                    result = again.ok ? await sendOne(item, csrf) : "login";
                }
                if (result === "sent") {
                    sent += 1;
                    removeItem(item.id);
                    continue;
                }
                if (result === "error") continue;
                updateItem(item.id, { status: "pending" });
                if (result === "login" || result === "csrf") {
                    state.loginNeeded = true;
                }
                break;
            }
        } finally {
            state.syncing = false;
            state.lastSyncAt = Date.now();
            state.lastSent = sent;
            if (sent) await refreshSnapshot({ force: true });
            emit();
        }
    };

    const sync = () => {
        if (navigator.locks?.request) {
            return navigator.locks.request("futuro-offline-sync", { ifAvailable: true }, (lock) => (lock ? runSync() : null));
        }
        return runSync();
    };

    const discardItem = async (id) => {
        const item = getQueue().find((entry) => entry.id === id);
        removeItem(id);
        if (!item || item.status !== "error" || !navigator.onLine) return;
        const snapshot = getSnapshot();
        try {
            await post({ id: item.id, kind: item.kind, action: "discard" }, snapshot?.csrf);
        } catch { /* el servidor ya lo tiene registrado como problema */ }
    };

    /* ---------- Formularios reales de salida y entrada ---------- */

    const fieldsOf = (form, submitter) => {
        let data;
        try { data = new FormData(form, submitter || undefined); } catch {
            data = new FormData(form);
            if (submitter?.name) data.append(submitter.name, submitter.value);
        }
        const fields = {};
        for (const [name, value] of data.entries()) {
            if (["csrfmiddlewaretoken", "offline_id", "_futuro_revision", "next"].includes(name) || typeof value !== "string") continue;
            fields[name] = value;
        }
        return fields;
    };

    const itemFromForm = (form, submitter) => {
        const idField = form.querySelector("[data-offline-id]");
        if (idField && !idField.value) idField.value = uuid();
        const kind = form.dataset.offlineKind;
        const fields = fieldsOf(form, submitter);
        const snapshot = getSnapshot();
        const vehicleSelect = form.querySelector('select[name="vehicle"]');
        const label = kind === "entry"
            ? form.dataset.vehicleLabel || "Vehículo"
            : (vehicleSelect?.selectedOptions[0]?.textContent || "Vehículo").trim();
        const item = {
            id: idField?.value || uuid(),
            kind,
            occurred_at: new Date(now()).toISOString(),
            offline: true,
            device: deviceLabel(),
            user_name: snapshot?.user?.name || "",
            label,
            fields,
            status: "pending",
            errors: [],
            created: Date.now(),
        };
        if (kind === "entry") item.movement_pk = Number(form.dataset.movementPk);
        return item;
    };

    const kindLabel = (item) => (item.kind === "entry" ? "La entrada" : "La salida");
    const goToShell = (path = SHELL_URL) => {
        const target = window.top || window;
        target.location.assign(path);
    };

    // Guardar el formulario en el equipo y abrir Portería sin conexión.
    const queueForm = (form, submitter) => {
        const item = itemFromForm(form, submitter);
        if (!addItem(item)) {
            window.alert("No se pudo guardar en este equipo: el navegador no tiene espacio o lo bloquea.");
            return false;
        }
        setFlash(`${kindLabel(item)} de ${item.label} quedó guardada en este equipo. Se envía sola cuando vuelva internet.`);
        remove(KEYS.draft);
        goToShell();
        return true;
    };

    // Si la red se corta durante el envío, la pantalla sin conexión toma este borrador.
    window.addEventListener("submit", (event) => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || !form.matches("form[data-offline-kind]") || event.defaultPrevented) return;
        if (!navigator.onLine) {
            event.preventDefault();
            queueForm(form, event.submitter);
            return;
        }
        const item = itemFromForm(form, event.submitter);
        const path = new URL(form.action || window.location.href, window.location.href).pathname;
        write(KEYS.draft, { item, path, at: Date.now() });
    });

    // Una pantalla del servidor después del envío significa que el servidor lo recibió.
    const settleDraft = () => {
        if (isShell) {
            const draft = read(KEYS.draft);
            remove(KEYS.draft);
            if (!draft?.item || draft.path !== window.location.pathname || Date.now() - draft.at > DRAFT_TTL_MS) return "";
            addItem(draft.item);
            return `${kindLabel(draft.item)} de ${draft.item.label} quedó guardada en este equipo. Se envía sola cuando vuelva internet.`;
        }
        remove(KEYS.draft);
        return "";
    };

    /* ---------- Aviso en las pantallas con conexión ---------- */

    const banner = () => {
        if (isShell || !isTop || !document.querySelector(".app-header")) return;
        let bar = document.querySelector("[data-offline-banner]");
        if (!bar) {
            bar = document.createElement("div");
            bar.className = "offline-banner";
            bar.dataset.offlineBanner = "";
            bar.setAttribute("role", "status");
            bar.setAttribute("aria-live", "polite");
            bar.hidden = true;
            document.body.appendChild(bar);
        }
        const { pending, errors } = counts();
        let text = "";
        let tone = "";
        let action = "Ver";
        if (!navigator.onLine) {
            text = pending ? `Sin conexión · ${pending} registro${pending === 1 ? "" : "s"} guardado${pending === 1 ? "" : "s"} en este equipo` : "Sin conexión · podés seguir registrando salidas y entradas";
            tone = "warning";
            action = "Abrir Portería sin conexión";
        } else if (errors) {
            text = `${errors} registro${errors === 1 ? "" : "s"} sin conexión con problema`;
            tone = "error";
            action = "Revisar";
        } else if (pending) {
            text = state.loginNeeded ? `${pending} registro${pending === 1 ? "" : "s"} esperando que inicies sesión` : `Enviando ${pending} registro${pending === 1 ? "" : "s"} cargado${pending === 1 ? "" : "s"} sin conexión…`;
            tone = "info";
        }
        bar.hidden = !text;
        bar.dataset.tone = tone;
        bar.replaceChildren();
        if (!text) return;
        const span = document.createElement("span");
        span.textContent = text;
        const link = document.createElement("a");
        link.href = SHELL_URL;
        link.textContent = action;
        bar.append(span, link);
    };

    /* ---------- Arranque ---------- */

    const registerWorker = () => {
        if (!("serviceWorker" in navigator) || !window.isSecureContext || (!desktopWeb && /Electron/i.test(navigator.userAgent))) return;
        navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => { /* el navegador no lo permite */ });
    };

    const pendingFlash = settleDraft();
    if (pendingFlash) setFlash(pendingFlash);
    document.querySelectorAll("[data-offline-id]").forEach((field) => { if (!field.value) field.value = uuid(); });

    // Cerrar sesión borra los datos guardados para trabajar sin conexión; los pendientes se conservan.
    document.addEventListener("click", (event) => {
        const link = event.target.closest?.('a[href="/salir/"]');
        if (!link) return;
        const { total } = counts();
        if (total && !window.confirm(`Hay ${total} registro${total === 1 ? "" : "s"} de Portería sin enviar en este equipo. Se van a enviar cuando alguien vuelva a ingresar acá. ¿Cerrar sesión igual?`)) {
            event.preventDefault();
            return;
        }
        remove(KEYS.snapshot);
    }, true);

    window.FuturoOffline = {
        KEYS, SHELL_URL, state, uuid, now, deviceLabel, getQueue, addItem, updateItem, removeItem, discardItem,
        getSnapshot, refreshSnapshot, sync, counts, takeFlash, queueForm, isShell, sentRefs,
        reachable: () => navigator.onLine && !state.unreachable,
    };

    if (!isTop) return;
    registerWorker();
    window.addEventListener("futuro-offline:change", banner);
    window.addEventListener("online", () => { banner(); sync(); });
    window.addEventListener("offline", banner);
    window.addEventListener("storage", (event) => { if (Object.values(KEYS).includes(event.key)) emit(); });
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") sync(); });
    window.setInterval(() => { if (counts().pending || state.loginNeeded) sync(); }, 20 * 1000);
    banner();
    window.setTimeout(async () => {
        if (!navigator.onLine) return;
        if (document.querySelector(".app-header")) await refreshSnapshot();
        sync();
    }, 1200);
})();
