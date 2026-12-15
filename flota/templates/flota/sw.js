{% autoescape off %}/* Futuro Construcciones · Portería sin conexión.
 *
 * - Los archivos estáticos se guardan en el equipo (tienen el contenido en el nombre).
 * - Las pantallas se piden siempre al servidor. Si no hay conexión, o la red no
 *   responde a tiempo, se muestra la pantalla de Portería sin conexión, que no
 *   contiene datos: los toma de lo guardado en el equipo.
 * - Nunca se guardan pantallas con datos ni respuestas de la API.
 */
const VERSION = "{{ version }}";
const SHELL_URL = "{{ shell_url }}";
const CACHE = `futuro-sin-conexion-${VERSION}`;
const NAV_TIMEOUT_MS = 8000;
const POST_TIMEOUT_MS = 20000;

const staticAssets = (html) => {
    const found = new Set();
    for (const match of html.matchAll(/(?:src|href)="(\/static\/[^"?#]+)(?:\?[^"]*)?"/g)) found.add(match[1]);
    return [...found];
};

self.addEventListener("install", (event) => {
    event.waitUntil((async () => {
        const cache = await caches.open(CACHE);
        const response = await fetch(SHELL_URL, { cache: "no-store", credentials: "same-origin" });
        if (!response.ok || response.redirected) throw new Error("No se pudo preparar Portería sin conexión.");
        const html = await response.clone().text();
        await cache.put(SHELL_URL, response);
        await cache.addAll(staticAssets(html));
        await self.skipWaiting();
    })());
});

self.addEventListener("activate", (event) => {
    event.waitUntil((async () => {
        const names = await caches.keys();
        await Promise.all(names.filter((name) => name.startsWith("futuro-sin-conexion-") && name !== CACHE)
            .map((name) => caches.delete(name)));
        await self.clients.claim();
    })());
});

const offlineShell = async () => {
    const cache = await caches.open(CACHE);
    const shell = await cache.match(SHELL_URL);
    if (shell) return shell;
    return new Response("<!doctype html><meta charset=utf-8><title>Sin conexión</title><p>Sin conexión. Volvé a intentar en unos minutos.</p>",
        { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } });
};

const withTimeout = (promise, ms) => new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then((value) => { clearTimeout(timer); resolve(value); }, (error) => { clearTimeout(timer); reject(error); });
});

// Sólo las pantallas de la garita esperan un tiempo máximo: el resto (exportes,
// importaciones) puede tardar y no debe confundirse con un corte de internet.
const PORTERIA = /^\/(?:|salidas\/nueva\/|entradas\/(?:\d+\/cerrar\/)?|sin-conexion\/)$/;

const navigation = async (event) => {
    const request = event.request;
    const url = new URL(request.url);
    const pending = fetch(request);
    // Si se abandona por demora, el envío sigue y el servidor evita duplicados con el código del formulario.
    event.waitUntil(pending.catch(() => null));
    try {
        if (!PORTERIA.test(url.pathname)) return await pending;
        return await withTimeout(pending, request.method === "GET" ? NAV_TIMEOUT_MS : POST_TIMEOUT_MS);
    } catch (error) {
        return offlineShell();
    }
};

// Los archivos con hash en el nombre no cambian nunca: primero el equipo.
// Los demás se piden a la red y lo guardado sólo se usa sin conexión.
const HASHED = /\.[0-9a-f]{12}\.[a-z0-9]+$/i;
const staticAsset = async (request) => {
    const cache = await caches.open(CACHE);
    const url = new URL(request.url);
    if (HASHED.test(url.pathname)) {
        const cached = await cache.match(request);
        if (cached) return cached;
    }
    try {
        const response = await fetch(request);
        if (response.ok && response.type === "basic") cache.put(request, response.clone());
        return response;
    } catch (error) {
        const cached = await cache.match(request, { ignoreSearch: true });
        if (cached) return cached;
        throw error;
    }
};

self.addEventListener("fetch", (event) => {
    const request = event.request;
    const url = new URL(request.url);
    if (url.origin !== self.location.origin) return;
    if (request.mode === "navigate") {
        // Safari pierde el cuerpo de los formularios con archivos (fotos, planillas) cuando
        // pasan por el service worker: sólo se intercepta lo que necesita el modo sin conexión.
        if (request.method !== "GET" && !PORTERIA.test(url.pathname)) return;
        event.respondWith(navigation(event));
        return;
    }
    if (request.method === "GET" && url.pathname.startsWith("/static/")) {
        event.respondWith(staticAsset(request));
    }
});
/* ---------- Notificaciones ---------- */

const ICON_URL = "{{ icon_url }}";

self.addEventListener("push", (event) => {
    let data = {};
    try { data = event.data ? event.data.json() : {}; } catch (error) { data = { title: "Futuro Construcciones", body: event.data ? event.data.text() : "" }; }
    const options = {
        body: data.body || "",
        icon: ICON_URL,
        data: { url: data.url || "/" },
        lang: "es-AR",
    };
    // Avisos del mismo viaje o del fichador se reemplazan en vez de acumularse.
    if (data.tag) { options.tag = data.tag; options.renotify = true; }
    event.waitUntil(self.registration.showNotification(data.title || "Futuro Construcciones", options));
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    const target = new URL(event.notification.data?.url || "/", self.location.origin);
    if (target.origin !== self.location.origin) return;
    event.waitUntil((async () => {
        const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        for (const client of windows) {
            if (new URL(client.url).origin === self.location.origin && "focus" in client) {
                await client.focus();
                if ("navigate" in client) await client.navigate(target.href);
                return;
            }
        }
        await self.clients.openWindow(target.href);
    })());
});
{% endautoescape %}
