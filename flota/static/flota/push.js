/* Notificaciones: activar, elegir avisos, probar y desactivar en este equipo. */
(() => {
    const root = document.querySelector("[data-push-settings]");
    if (!root) return;
    const form = root.querySelector("[data-push-form]");
    const status = root.querySelector("[data-push-status]");
    const saveButton = root.querySelector("[data-push-save]");
    const testButton = root.querySelector("[data-push-test]");
    const offButton = root.querySelector("[data-push-off]");
    const publicKey = root.dataset.publicKey;
    const show = (selector) => { const element = root.querySelector(selector); if (element) element.hidden = false; };
    const say = (text) => { if (status) status.textContent = text; };
    const disable = () => form?.querySelectorAll("input, select, button").forEach((element) => { element.disabled = true; });

    const isIos = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const standalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
    const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && window.isSecureContext;

    const post = async (url, body) => {
        const response = await fetch(url, {
            method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRFToken": root.dataset.csrf, "X-Requested-With": "XMLHttpRequest" },
            body: JSON.stringify(body),
        });
        let data = {};
        try { data = await response.json(); } catch { /* respuesta sin JSON */ }
        if (!response.ok) throw Object.assign(new Error(data.error || "No se pudo completar."), { status: response.status });
        return data;
    };

    const deviceLabel = () => {
        const ua = navigator.userAgent;
        const system = /Android/.test(ua) ? "Android" : isIos ? "iPhone" : /Windows/.test(ua) ? "PC Windows" : /Mac/.test(ua) ? "Mac" : "Equipo";
        const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
        return browser ? `${system} · ${browser}` : system;
    };

    const keyBytes = (base64) => {
        const padded = (base64 + "=".repeat((4 - (base64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
        return Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
    };

    const readForm = () => ({
        kinds: [...form.querySelectorAll("input[name=kinds]:checked")].map((input) => input.value),
        overdue_hours: Number(form.querySelector("select[name=overdue_hours]")?.value || 8),
    });

    const fill = (data) => {
        form.querySelectorAll("input[name=kinds]").forEach((input) => { input.checked = data.kinds.includes(input.value); });
        const hours = form.querySelector("select[name=overdue_hours]");
        if (hours && data.overdue_hours) hours.value = String(data.overdue_hours);
    };

    let subscription = null;
    const setMode = (subscribed) => {
        saveButton.textContent = subscribed ? "Guardar cambios" : "Activar en este equipo";
        testButton.hidden = !subscribed;
        offButton.hidden = !subscribed;
        say(subscribed ? "Las notificaciones están activadas en este equipo." : "Las notificaciones no están activadas en este equipo.");
    };

    const registration = async () => {
        await navigator.serviceWorker.register("/sw.js", { scope: "/" });
        return navigator.serviceWorker.ready;
    };

    const subscribe = async () => {
        const reg = await registration();
        const options = { userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) };
        try {
            return await reg.pushManager.subscribe(options);
        } catch (error) {
            // Una suscripción vieja con otra clave del servidor: se reemplaza.
            const old = await reg.pushManager.getSubscription();
            if (!old) throw error;
            await old.unsubscribe();
            return reg.pushManager.subscribe(options);
        }
    };

    const init = async () => {
        if (!form) return;
        if (window.desktopApp) { show("[data-push-desktop]"); disable(); say(""); return; }
        if (!supported) { show(isIos && !standalone ? "[data-push-ios]" : "[data-push-unsupported]"); disable(); say(""); return; }
        if (!publicKey) { disable(); say(""); return; }
        if (Notification.permission === "denied") show("[data-push-denied]");
        form.querySelectorAll("input[name=kinds]").forEach((input) => { input.checked = true; });
        try {
            const reg = await registration();
            subscription = await reg.pushManager.getSubscription();
            if (subscription) {
                const data = await post(root.dataset.urlState, { endpoint: subscription.endpoint });
                if (data.subscribed) { fill(data); setMode(true); return; }
            }
        } catch { /* se ofrece activar igual */ }
        setMode(false);
    };

    form?.addEventListener("submit", async (event) => {
        event.preventDefault();
        const choice = readForm();
        if (!choice.kinds.length) { say("Elegí al menos un aviso, o desactivá las notificaciones en este equipo."); return; }
        saveButton.disabled = true;
        try {
            if (Notification.permission !== "granted") {
                const permission = await Notification.requestPermission();
                if (permission !== "granted") { show("[data-push-denied]"); say("No se dio permiso para mostrar notificaciones."); return; }
            }
            subscription = subscription || await subscribe();
            const json = subscription.toJSON();
            await post(root.dataset.urlSave, { endpoint: json.endpoint, keys: json.keys, label: deviceLabel(), ...choice });
            setMode(true);
            say("Listo: este equipo va a recibir los avisos elegidos.");
        } catch (error) {
            say(`No se pudieron activar las notificaciones. ${error.message || ""}`.trim());
        } finally {
            saveButton.disabled = false;
        }
    });

    testButton?.addEventListener("click", async () => {
        if (!subscription) return;
        testButton.disabled = true;
        try {
            const data = await post(root.dataset.urlTest, { endpoint: subscription.endpoint });
            say(data.sent ? "Te mandamos una prueba: debería aparecer en unos segundos." : "No se pudo enviar la prueba. Probá desactivar y volver a activar.");
        } catch (error) {
            say(error.message);
        } finally {
            testButton.disabled = false;
        }
    });

    offButton?.addEventListener("click", async () => {
        if (!subscription) return;
        offButton.disabled = true;
        try {
            await post(root.dataset.urlDelete, { endpoint: subscription.endpoint });
            await subscription.unsubscribe();
            window.location.reload();
        } catch (error) {
            say(error.message);
            offButton.disabled = false;
        }
    });

    root.ownerDocument.addEventListener("click", async (event) => {
        const button = event.target.closest("[data-push-remove]");
        if (!button) return;
        button.disabled = true;
        try {
            await post(root.dataset.urlDelete, { id: Number(button.dataset.pushRemove) });
            window.location.reload();
        } catch {
            button.disabled = false;
        }
    });

    init();
})();
