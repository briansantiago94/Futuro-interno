/* Interacciones compartidas. Funciona también con el protocolo local de Electron.
   Atributos para las plantillas (ver la guía al inicio de styles.css):
   data-confirm, data-confirm-title, data-confirm-label, data-confirm-tone="danger" · confirmación antes de enviar
   data-dialog-close · cierra el diálogo de alta/edición (además de los enlaces "Volver")
   data-entry-section="own|external" · secciones del selector de tipo de entrada
   data-counter="always|off", data-maxlength · contador de caracteres
   data-check-picker (y sus partes) · selector múltiple con casillas
   data-sync-query · enlace que copia los filtros de su formulario
   data-print-report · imprime la versión aislada de una exportación
   data-tabs · pestañas en la misma página
   data-processing-label · texto del botón mientras se envía
   window.FuturoApp: showFeedback(texto, {tone}), confirm({...}), announce(texto), enhance(raíz) */
(() => {
    const doc = document;
    const isTop = window.self === window.top;
    const compactNav = window.matchMedia("(max-width: 980px)");
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let sequence = 0;

    const element = (tag, className, text) => {
        const node = doc.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };
    const focusableSelector = 'a[href], button:not([disabled]), input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, iframe, [tabindex]:not([tabindex="-1"])';
    const focusables = (root) => Array.from(root.querySelectorAll(focusableSelector))
        .filter((node) => node.getClientRects().length && !node.closest("[inert], [hidden]"));
    const cleanText = (node) => (node?.textContent || "").replace(/\s+/g, " ").replace(/×$/, "").trim();
    const safeStorage = {
        get(key) { try { return window.sessionStorage.getItem(key); } catch { return null; } },
        set(key, value) { try { window.sessionStorage.setItem(key, value); } catch { /* sin almacenamiento de sesión */ } },
        remove(key) { try { window.sessionStorage.removeItem(key); } catch { /* sin almacenamiento de sesión */ } },
    };

    const announce = (text) => {
        const region = doc.querySelector("[data-live-announcer]");
        if (!region || !text) return;
        region.textContent = "";
        window.setTimeout(() => { region.textContent = text; }, 40);
    };

    window.FuturoTheme?.apply(window.FuturoTheme.get());
    // Los menús solo animan el cierre después de haberse abierto una vez.
    doc.addEventListener("toggle", (event) => {
        if (event.target instanceof Element && event.target.matches(".row-menu, .user-menu")) event.target.classList.add("was-opened");
    }, true);
    /* Al cambiar el tema, los íconos de la barra se animan solos (sin abrir menús) y
       los botones de la página dan un saltito en cascada de arriba hacia abajo. */
    const replay = (node, className, ms) => {
        node.classList.remove(className);
        void node.offsetWidth;
        node.classList.add(className);
        window.setTimeout(() => node.classList.remove(className), ms);
    };
    // Momento (0 a 1) en que el círculo, con la curva .45,0,.2,1, alcanza una fracción del radio.
    const bezier = (t, p1, p2) => 3 * p1 * t * (1 - t) ** 2 + 3 * p2 * t * t * (1 - t) + t ** 3;
    const circleArrival = (fraction) => {
        for (let step = 0; step <= 240; step += 1) {
            const t = step / 240;
            if (bezier(t, 0, 1) >= fraction) return bezier(t, .45, .2);
        }
        return 1;
    };
    // Cada cosa se anima justo cuando el círculo termina de cubrirla: antes, lo que queda
    // fuera del círculo es una foto fija del tema anterior y el salto no se vería.
    const wakeAfterTheme = (x, y, radius, duration) => {
        const height = window.innerHeight;
        const touch = (box) => {
            const dx = Math.max(Math.abs(box.left - x), Math.abs(box.right - x));
            const dy = Math.max(Math.abs(box.top - y), Math.abs(box.bottom - y));
            return Math.max(0, circleArrival(Math.min(1, Math.hypot(dx, dy) / radius)) * duration);
        };
        [
            "[data-theme-toggle]", ".settings-menu > summary", ".notifications-menu > summary", ".user-menu > summary",
        ].map((selector) => doc.querySelector(selector)).filter((node) => node && node.getClientRects().length)
            .forEach((node) => window.setTimeout(() => replay(node, "theme-wake", 1100), touch(node.getBoundingClientRect())));
        // Saltan las filas completas y, dentro de ellas, sus íconos y botones.
        [...doc.querySelectorAll("main :is(.outside-row, tbody > tr:not(.note-row), .user-card, .button, .action-dot-button, .tag, svg.ico), .gate-dock .button")]
            .filter((node) => !node.parentElement?.closest(".button, .action-dot-button, summary, .header-actions"))
            .map((node) => [node, node.getBoundingClientRect()])
            .filter(([, box]) => box.width && box.bottom > 0 && box.top < height)
            .slice(0, 160)
            .forEach(([node, box]) => window.setTimeout(() => replay(node, "theme-hop", 600), touch(box)));
    };
    /* Cambio de tema: el tema nuevo se expande en un círculo desde el sol o la luna. */
    let themeTransition = null;
    doc.addEventListener("click", (event) => {
        const button = event.target.closest("[data-theme-toggle]");
        if (!button || themeTransition) return;
        let theme = "";
        const swap = () => { theme = window.FuturoTheme?.toggle() || ""; };
        const done = () => announce(theme === "dark" ? "Modo oscuro activado." : "Modo claro activado.");
        const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (calm || typeof doc.startViewTransition !== "function") { swap(); done(); return; }
        const box = button.getBoundingClientRect();
        const x = box.left + box.width / 2;
        const y = box.top + box.height / 2;
        const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
        const duration = 1900;
        themeTransition = doc.startViewTransition(swap);
        themeTransition.ready.then(() => {
            doc.documentElement.animate(
                { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
                { duration, easing: "cubic-bezier(.45, 0, .2, 1)", pseudoElement: "::view-transition-new(root)" },
            );
            wakeAfterTheme(x, y, radius, duration);
        }).catch(() => {});
        themeTransition.finished.finally(() => { themeTransition = null; done(); });
    });

    const updateElapsedTimes = (root = doc) => {
        const now = (window.FuturoControls?.time?.now() || new Date()).getTime();
        root.querySelectorAll("[data-elapsed-since]").forEach((node) => {
            const started = Date.parse(node.dataset.elapsedSince);
            if (!Number.isFinite(started)) return;
            const minutes = Math.max(0, Math.floor((now - started) / 60000));
            let text = "Hace menos de un minuto";
            if (minutes > 0) {
                const days = Math.floor(minutes / 1440);
                const hours = Math.floor(minutes / 60) % 24;
                const remainder = minutes % 60;
                const parts = [];
                if (days) parts.push(`${days} día${days === 1 ? "" : "s"}`);
                if (hours) parts.push(`${hours} hora${hours === 1 ? "" : "s"}`);
                if (remainder && parts.length < 2) parts.push(`${remainder} minuto${remainder === 1 ? "" : "s"}`);
                text = `Hace ${parts.join(", ")}`;
            }
            if (node.textContent !== text) node.textContent = text;
        });
    };
    window.setInterval(() => updateElapsedTimes(), 60000);
    doc.addEventListener("visibilitychange", () => { if (!doc.hidden) updateElapsedTimes(); });
    window.addEventListener("pageshow", () => updateElapsedTimes());

    /* Avisos: éxito e información se van solos; advertencias y errores quedan fijos. */
    const flashDelay = () => Number(doc.querySelector("[data-flash-region]")?.dataset.dismissDelay) || 3500;
    const flashList = () => doc.querySelector("[data-flash-list]") || doc.querySelector("[data-flash-region]");
    const flashTone = (message) => ["error", "warning", "info", "success"].find((tone) => message.classList.contains(tone)) || "info";
    const dismissFlashMessage = (message) => {
        if (!message || message.classList.contains("is-hiding")) return;
        message.classList.add("is-hiding");
        window.setTimeout(() => message.remove(), reduceMotion.matches ? 0 : 220);
    };
    const initializeFlashMessages = (root = doc) => {
        root.querySelectorAll("[data-flash-message]").forEach((message) => {
            if (message.dataset.flashReady === "true") return;
            message.dataset.flashReady = "true";
            message.querySelector("[data-dismiss-message]")?.addEventListener("click", () => dismissFlashMessage(message));
            const tone = flashTone(message);
            if (message.dataset.persistent === "true" || tone === "error" || tone === "warning") return;
            let timer = null;
            const schedule = () => { window.clearTimeout(timer); timer = window.setTimeout(() => dismissFlashMessage(message), tone === "success" ? 2000 : flashDelay()); };
            const pause = () => window.clearTimeout(timer);
            message.addEventListener("mouseenter", pause);
            message.addEventListener("mouseleave", schedule);
            message.addEventListener("focusin", pause);
            message.addEventListener("focusout", schedule);
            schedule();
        });
    };
    const showFeedback = (text, { tone = "success", error = false } = {}) => {
        const list = flashList();
        if (!list || !text) return;
        const finalTone = error ? "error" : tone;
        const message = element("div", `message ${finalTone}`);
        message.dataset.flashMessage = "";
        if (finalTone === "error" || finalTone === "warning") {
            message.setAttribute("role", "alert");
            message.dataset.persistent = "true";
        }
        const dismiss = element("button", "message-dismiss", "×");
        dismiss.type = "button";
        dismiss.dataset.dismissMessage = "";
        dismiss.setAttribute("aria-label", "Cerrar aviso");
        message.append(element("span", "message-text", text), dismiss);
        list.append(message);
        initializeFlashMessages(list);
    };
    const collectFlash = (page) => Array.from(page.querySelectorAll("[data-flash-message], .messages .message"))
        .map((message) => ({ text: cleanText(message.querySelector(".message-text") || message), tone: flashTone(message) }))
        .filter((item) => item.text);
    const syncFlashMessages = (nextDocument) => {
        const list = flashList();
        if (!list) return;
        nextDocument.querySelectorAll("[data-flash-message]").forEach((message) => list.append(message));
        initializeFlashMessages(list);
    };
    // Avisos que sobreviven a una recarga (por ejemplo, después de guardar en un diálogo).
    const pendingFlashKey = "futuro:pending-flash";
    const stashFlash = (items) => { if (items.length) safeStorage.set(pendingFlashKey, JSON.stringify(items)); };
    const restoreFlash = () => {
        const raw = safeStorage.get(pendingFlashKey);
        if (!raw) return;
        safeStorage.remove(pendingFlashKey);
        try { JSON.parse(raw).forEach((item) => showFeedback(item.text, { tone: item.tone })); } catch { /* dato inválido */ }
    };
    initializeFlashMessages();
    restoreFlash();

    /* Posición de desplazamiento entre recargas. */
    const scrollKey = `preserved-scroll:${window.location.pathname}`;
    const preserveScroll = () => safeStorage.set(scrollKey, JSON.stringify({ x: window.scrollX, y: window.scrollY }));
    const savedScroll = safeStorage.get(scrollKey);
    if (savedScroll) {
        safeStorage.remove(scrollKey);
        try {
            const position = JSON.parse(savedScroll);
            window.requestAnimationFrame(() => window.scrollTo(position.x, position.y));
        } catch { /* dato inválido */ }
    }

    /* La entrada escalonada ocurre una sola vez: lo que se reemplaza después no se anima. */
    window.setTimeout(() => doc.documentElement.classList.add("is-settled"),
        doc.documentElement.classList.contains("is-first-load") ? 1700 : 1000);

    /* Navegación: estado activo, menú colapsable y altura de la cabecera. */
    const header = doc.querySelector("[data-app-header]");
    const nav = doc.querySelector("[data-nav]");
    const navToggle = doc.querySelector("[data-nav-toggle]");
    const linkScore = (link, current) => {
        const target = new URL(link.href, current);
        if (target.origin !== current.origin) return 0;
        const prefixes = [target.pathname, ...(link.dataset.navMatch || "").split(/\s+/).filter(Boolean)];
        const matched = Math.max(0, ...prefixes.map((prefix) => (
            (prefix === "/" ? current.pathname === "/" : current.pathname.startsWith(prefix)) ? prefix.length : 0
        )));
        if (!matched || target.searchParams.get("section") !== current.searchParams.get("section")) return 0;
        return matched + (target.searchParams.get("section") ? 100 : 0) + (link.closest(".menu-panel") ? 0 : 0.5);
    };
    const headerMenuPanel = (menu) => menu._floatingPanel || menu.querySelector(".menu-panel, .row-menu-panel");
    const initializeSidebarModules = () => {
        const modules = Array.from(nav?.querySelectorAll("[data-sidebar-module]") || []);
        const closeModules = (except = null) => {
            modules.forEach((module) => { if (module !== except) module.open = false; });
        };
        closeModules();
        nav?.addEventListener('mouseleave', () => closeModules());
        doc.addEventListener("click", (event) => {
            const module = event.target.closest("[data-sidebar-module]");
            if (!modules.includes(module)) {
                closeModules();
                return;
            }
            const heading = event.target.closest("summary");
            if (heading === module.querySelector("summary")) {
                event.preventDefault();
                const shouldOpen = !module.open;
                closeModules();
                module.open = shouldOpen;
            } else if (event.target.closest("a[href]")) {
                closeModules();
            }
        });
    };
    initializeSidebarModules();

    const updateNavigation = () => {
        if (!header) return;
        const current = new URL(window.location.href);
        const links = Array.from(header.querySelectorAll("a[href]:not(.brand)"));
        doc.querySelectorAll("body > .header-menu-panel-floating a[href]").forEach((link) => links.push(link));
        const scores = links.map((link) => linkScore(link, current));
        const best = Math.max(0, ...scores);
        links.forEach((link, index) => {
            if (best > 0 && scores[index] === best) link.setAttribute("aria-current", "page");
            else link.removeAttribute("aria-current");
        });
        header.querySelectorAll("details:not([data-sidebar-module])").forEach((menu) => {
            menu.querySelector("summary")?.classList.toggle("is-current", Boolean(headerMenuPanel(menu)?.querySelector('[aria-current="page"]')));
        });
        nav?.querySelectorAll("[data-sidebar-module]").forEach((module) => {
            const active = Boolean(module.querySelector('a[aria-current="page"]'));
            module.querySelector("summary")?.classList.toggle("is-current", active);
            module.open = false;
        });
        const userName = header.querySelector(".user-name");
        if (userName) userName.title = userName.textContent.trim();
    };
    const setNavOpen = (open, { focus = false } = {}) => {
        if (!nav || !navToggle) return;
        nav.classList.toggle("is-open", open);
        doc.body.classList.toggle('nav-open', open);
        navToggle.setAttribute("aria-expanded", String(open));
        // Con el menú abierto, el resto de la pantalla no recibe foco ni toques.
        doc.querySelector("main.page")?.toggleAttribute("inert", open);
        const label = navToggle.querySelector(".sr-only");
        if (label) label.textContent = open ? "Cerrar menú" : "Menú";
        if (open && focus) (nav.querySelector('[aria-current="page"]') || focusables(nav)[0])?.focus({ preventScroll: true });
    };
    const syncNavMode = () => {
        nav?.querySelectorAll("details.nav-menu").forEach((menu) => {
            resetFloatingMenu(menu);
            menu.open = compactNav.matches;
        });
        if (!compactNav.matches) setNavOpen(false);
    };
    navToggle?.addEventListener("click", () => setNavOpen(!nav.classList.contains("is-open"), { focus: true }));
    nav?.addEventListener("click", (event) => { if (event.target.closest("a[href]") && compactNav.matches) setNavOpen(false); });
    doc.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || !nav?.classList.contains("is-open")) return;
        setNavOpen(false);
        navToggle.focus({ preventScroll: true });
    });
    doc.addEventListener("pointerdown", (event) => {
        if (nav?.classList.contains("is-open") && !header.contains(event.target)) setNavOpen(false);
    });
    if (header && "ResizeObserver" in window) {
        new ResizeObserver(() => doc.documentElement.style.setProperty("--header-h", `${header.offsetHeight}px`)).observe(header);
    }

    /* Reloj: hora de la zona del servidor; avisa si el equipo tiene otra hora o zona. */
    const liveClock = doc.querySelector("[data-live-clock]");
    if (liveClock) {
        const time = window.FuturoControls?.time;
        const dateElement = liveClock.querySelector("[data-clock-date]");
        const timeElement = liveClock.querySelector("[data-clock-time]");
        const zone = time?.zone;
        const formatter = (options) => {
            try { return new Intl.DateTimeFormat("es-AR", { ...options, timeZone: zone || undefined }); }
            catch { return new Intl.DateTimeFormat("es-AR", options); }
        };
        const dateFormatter = formatter({ day: "numeric", month: "long", year: "numeric" });
        const timeFormatter = formatter({ hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
        const warning = time?.warning();
        if (warning) {
            liveClock.classList.add("is-offset");
            liveClock.title = warning;
            // El aviso también se lee sin pasar el mouse (en el celular no hay hover).
            const note = doc.createElement("span");
            note.className = "live-clock-warning";
            note.textContent = "Hora sin confirmar";
            liveClock.append(note);
        }
        let lastDate = "";
        let timer = null;
        const tick = () => {
            const now = time ? time.now() : new Date();
            timeElement.textContent = timeFormatter.format(now);
            const dateText = dateFormatter.format(now).replace(/ de ([a-záéíóúüñ])/, (_, letter) => ` de ${letter.toUpperCase()}`);
            if (dateText !== lastDate) {
                lastDate = dateText;
                dateElement.textContent = dateText;
            }
            timer = window.setTimeout(tick, 1000 - now.getMilliseconds() + 10);
        };
        doc.addEventListener("visibilitychange", () => {
            window.clearTimeout(timer);
            if (!doc.hidden) tick();
        });
        tick();
    }

    /* Diálogos: foco atrapado y confirmaciones. */
    doc.addEventListener("keydown", (event) => {
        if (event.key !== "Tab") return;
        const dialogs = doc.querySelectorAll("dialog[open]");
        const dialog = dialogs[dialogs.length - 1];
        if (!dialog) return;
        const items = focusables(dialog);
        if (!items.length) { event.preventDefault(); return; }
        const first = items[0];
        const last = items[items.length - 1];
        const outside = !dialog.contains(doc.activeElement);
        if (event.shiftKey && (outside || doc.activeElement === first)) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && (outside || doc.activeElement === last)) { event.preventDefault(); first.focus(); }
    });

    const openConfirm = ({ title, message, confirmLabel = "Confirmar", cancelLabel = "Cancelar", tone = "", opener = null, onConfirm = null }) => new Promise((resolve) => {
        // Un menú abierto quedaría detrás del diálogo: se cierra y el foco vuelve a su botón.
        const menuOwner = opener?.closest?.(".row-menu-panel, .menu-panel")?._menuOwner;
        closeFloatingMenus();
        const returnFocus = menuOwner?.querySelector("summary") || opener;
        const dialog = element("dialog", `app-dialog action-confirm-dialog${tone === "danger" ? " tone-danger" : ""}`);
        const heading = element("h2", "", title || "Confirmar");
        heading.id = `dialog-title-${++sequence}`;
        const copy = element("p", "", message || "¿Confirmás esta operación?");
        copy.id = `dialog-copy-${sequence}`;
        dialog.setAttribute("aria-labelledby", heading.id);
        dialog.setAttribute("aria-describedby", copy.id);
        const error = element("div", "alert error dialog-error");
        error.setAttribute("role", "alert");
        error.hidden = true;
        const actions = element("div", "dialog-actions");
        const cancel = element("button", "button", cancelLabel);
        cancel.type = "button";
        const confirm = element("button", `button ${tone === "danger" ? "danger" : "primary"}`, confirmLabel);
        confirm.type = "button";
        actions.append(cancel, confirm);
        dialog.append(heading, copy, error, actions);
        heading.classList.add('dialog-heading');
        const dismiss = element('button', 'dialog-close', '×');
        dismiss.type = 'button';
        dismiss.setAttribute('aria-label', 'Cerrar diálogo');
        dismiss.addEventListener('click', () => { if (!busy) dialog.close('cancel'); });
        heading.append(dismiss);
        let busy = false;
        const setBusy = (value) => {
            busy = value;
            confirm.disabled = value;
            cancel.disabled = value;
            dismiss.disabled = value;
            confirm.textContent = value ? "Procesando…" : confirmLabel;
            dialog.setAttribute("aria-busy", String(value));
        };
        const showError = (text) => {
            // Si el diálogo ya se cerró (Esc repetido mientras procesaba), el error se avisa igual.
            if (!dialog.isConnected) { showFeedback(`No se completó la operación. ${text}`, { tone: "error" }); return; }
            error.replaceChildren(element("strong", "alert-title", "No se completó la operación"), element("p", "", text));
            error.hidden = false;
            setBusy(false);
            cancel.focus();
        };
        dialog.addEventListener("cancel", (event) => { if (busy) event.preventDefault(); });
        dialog.addEventListener("close", () => {
            dialog.remove();
            if (returnFocus?.isConnected) returnFocus.focus({ preventScroll: true });
            resolve(dialog.returnValue === "confirm");
        });
        cancel.addEventListener("click", () => dialog.close("cancel"));
        // Tocar fuera de la caja equivale a cancelar.
        dialog.addEventListener("click", (event) => {
            if (busy || event.target !== dialog) return;
            const box = dialog.getBoundingClientRect();
            if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dialog.close("cancel");
        });
        confirm.addEventListener("click", async () => {
            if (busy) return;
            if (!onConfirm) { dialog.close("confirm"); return; }
            setBusy(true);
            try {
                await onConfirm({ close: () => dialog.close("confirm"), showError });
            } catch (failure) {
                showError(failure?.message || "Revisá la conexión e intentá nuevamente.");
            }
        });
        doc.body.append(dialog);
        dialog.showModal();
        (tone === "danger" ? cancel : confirm).focus();
    });

    /* Lectura de respuestas: distingue un guardado real de un error (UI-2). */
    const statusMessage = (status) => {
        if (status === 403) return "No tenés permiso para esta acción.";
        if (status === 404) return "El registro ya no existe.";
        if (status === 400) return "Los datos enviados no son válidos.";
        if (status >= 500) return "La aplicación no pudo completar la operación.";
        return `La operación falló (error ${status}).`;
    };
    const pageErrors = (page) => {
        const texts = [
            ...Array.from(page.querySelectorAll("[data-flash-message].error, .messages .message.error, .message.error"), (node) => cleanText(node.querySelector(".message-text") || node)),
            ...Array.from(page.querySelectorAll(".errorlist li"), cleanText),
            ...Array.from(page.querySelectorAll(".warning-strong, [data-page-error]"), cleanText),
        ].filter(Boolean);
        return Array.from(new Set(texts));
    };
    // En la app de escritorio un POST redirigido llega como 200 con el destino (cabecera o meta): se sigue por GET.
    const desktopRedirect = (response, page) => response.headers.get("x-futuro-redirect")
        || page?.querySelector('meta[name="futuro-redirect"]')?.getAttribute("content") || "";
    const readResponse = async (response, { follow = true } = {}) => {
        const type = response.headers.get("content-type") || "";
        const text = await response.text().catch(() => "");
        const page = type.includes("text/html") ? new DOMParser().parseFromString(text, "text/html") : null;
        const redirect = response.ok && follow ? desktopRedirect(response, page) : "";
        if (redirect) {
            const target = new URL(redirect, window.location.href);
            let next;
            try {
                next = await fetch(target.href, { credentials: "same-origin", cache: "no-store" });
            } catch {
                return { ok: false, error: "No se pudo mostrar el resultado. Recargá la pantalla para ver el estado actual." };
            }
            const result = await readResponse(next, { follow: false });
            return result.ok ? { ...result, url: next.url || target.href } : result;
        }
        const errors = page ? pageErrors(page) : [];
        if (!response.ok) {
            const detail = errors[0] || (page ? cleanText(page.querySelector("main h1, h1")) : text.trim().slice(0, 240));
            return { ok: false, error: [statusMessage(response.status), detail].filter(Boolean).join(" ") };
        }
        if (errors.length) return { ok: false, error: errors.join(" "), page };
        if (page?.querySelector(".login-shell")) return { ok: false, error: "La sesión se cerró. Volvé a ingresar e intentá nuevamente." };
        if (!page?.querySelector("main.page")) return { ok: false, error: "La aplicación respondió de forma inesperada. Recargá la pantalla para ver el estado actual." };
        return { ok: true, page, url: response.url || window.location.href };
    };

    const closePath = /\/(entradas|accesos|hormigon|proveedores)\/\d+\/(cerrar|salida)\/?$/;
    const suggestedCreatePath = /\/(obras\/nueva|configuracion\/proveedores\/nuevo)\/?$/;
    const formDataWith = (form, submitter) => {
        try { return new FormData(form, submitter || undefined); } catch {
            const data = new FormData(form);
            if (submitter?.name) data.append(submitter.name, submitter.value);
            return data;
        }
    };

    // Confirmación genérica con data-confirm; corre antes del bloqueo de doble envío.
    doc.addEventListener("submit", (event) => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement)) return;
        const submitter = event.submitter;
        const source = submitter?.dataset.confirm !== undefined ? submitter : (form.dataset.confirm !== undefined ? form : null);
        if (!source) return;
        if (form.dataset.confirmed === "true") { delete form.dataset.confirmed; return; }
        event.preventDefault();
        event.stopImmediatePropagation();
        const label = cleanText(submitter) || "Confirmar";
        const danger = source.dataset.confirmTone === "danger" || Boolean(submitter?.matches(".danger, .danger-outline"));
        openConfirm({
            title: source.dataset.confirmTitle || label,
            message: source.dataset.confirm || "¿Confirmás esta operación?",
            confirmLabel: source.dataset.confirmLabel || label,
            tone: danger ? "danger" : "",
            opener: submitter,
        }).then((accepted) => {
            if (!accepted || !form.isConnected) return;
            form.dataset.confirmed = "true";
            form.requestSubmit(submitter && submitter.form === form ? submitter : undefined);
        });
    }, true);

    const replaceMainWith = (page, url) => {
        const currentMain = doc.querySelector("main.page");
        const nextMain = page.querySelector("main.page");
        const target = new URL(url, window.location.href);
        if (!currentMain || !nextMain || target.pathname !== window.location.pathname || nextMain.querySelector("script")) {
            stashFlash(collectFlash(page));
            preserveScroll();
            window.location.assign(target.href);
            return;
        }
        const position = { x: window.scrollX, y: window.scrollY };
        closeFloatingMenus();
        currentMain.innerHTML = nextMain.innerHTML;
        syncFlashMessages(page);
        doc.title = page.title || doc.title;
        if (target.href !== window.location.href) window.history.replaceState(window.history.state, "", target.href);
        enhance(currentMain);
        updateNavigation();
        window.requestAnimationFrame(() => window.scrollTo(position.x, position.y));
        doc.dispatchEvent(new CustomEvent("app:content-updated"));
    };

    // Cierres (registrar salida) y altas sugeridas: confirmación y envío con respuesta verificada (UI-2, UI-17).
    if (isTop) {
        doc.addEventListener("submit", (event) => {
            const form = event.target;
            if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post" || event.defaultPrevented) return;
            if (form.dataset.confirm !== undefined || event.submitter?.dataset.confirm !== undefined) return;
            const url = new URL(form.action || window.location.href, window.location.href);
            const isClosing = closePath.test(url.pathname);
            const suggested = suggestedCreatePath.test(url.pathname) ? form.querySelector('[name="suggested_name"]')?.value : "";
            if (!isClosing && !suggested) return;
            event.preventDefault();
            event.stopImmediatePropagation();
            const submitter = event.submitter;
            const title = cleanText(submitter) || (isClosing ? "Registrar salida" : "Agregar");
            openConfirm({
                title,
                message: isClosing ? "Confirmá para registrar esta operación." : `Se agregará «${suggested}» a la lista habitual.`,
                opener: submitter,
                onConfirm: async ({ close, showError }) => {
                    let response;
                    try {
                        response = await fetch(url.href, {
                            method: "POST", body: formDataWith(form, submitter), credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" },
                        });
                    } catch {
                        // Sin internet: la entrada queda guardada en el equipo y se envía al volver la conexión.
                        if (form.matches("[data-offline-kind]") && window.FuturoOffline) {
                            close();
                            window.FuturoOffline.queueForm(form, submitter);
                            return;
                        }
                        showError("No se pudo conectar con la aplicación. Revisá que siga abierta e intentá nuevamente.");
                        return;
                    }
                    const result = await readResponse(response);
                    // Avisos que se resuelven en el formulario (KM, hora de salida): mostrarlo con el aviso.
                    if (!result.ok && result.page?.querySelector("main.page form .warning-strong")) {
                        close();
                        replaceMainWith(result.page, url.href);
                        return;
                    }
                    if (!result.ok) { showError(result.error); return; }
                    close();
                    replaceMainWith(result.page, result.url);
                },
            });
        }, true);
    }

    /* Altas y ediciones en un diálogo con el formulario real (iframe). */
    const formPath = /\/(nueva?-|nuevo\/|editar\/|editar$|nueva\/|nuevo$)/;
    const registrationPath = /\/(salidas\/nueva|nueva-entrada|choferes\/nuevo|obras\/nueva|vehiculos\/nuevo|usuarios\/nuevo|asistencia\/personal\/nuevo|asistencia\/grupos\/nuevo|configuracion\/proveedores\/nuevo|marcar)\/?$/;
    const entryFormPath = /\/entradas\/\d+\/cerrar\/?$/;
    const tollEditPath = /\/peajes\/movimientos\/\d+\/?$/;
    const fullPageForm = /^\/(excel|asistencia\/cargas)(\/|$)/;
    const shouldOpen = (url) => url.origin === window.location.origin && !fullPageForm.test(url.pathname)
        && (url.pathname === "/entradas/" || entryFormPath.test(url.pathname) || tollEditPath.test(url.pathname) || formPath.test(url.pathname) || registrationPath.test(url.pathname));

    const setupEntryMode = (frameDoc) => {
        if (frameDoc.querySelector("[data-entry-mode]") || frameDoc.location.pathname !== "/entradas/") return;
        const sections = Array.from(frameDoc.querySelectorAll("main.page > section"));
        const byHeading = (text) => sections.find((section) => section.querySelector("h2")?.textContent.includes(text));
        const own = frameDoc.querySelector('[data-entry-section="own"]') || byHeading("Cerrar viajes");
        const external = frameDoc.querySelector('[data-entry-section="external"]') || byHeading("Entrada sin salida");
        if (!own || !external) return;
        sections.filter((section) => section !== own && section !== external).forEach((section) => { section.hidden = true; });
        // Mismo lenguaje que el formulario de salida: un campo con dos opciones, no una tarjeta con interruptor.
        const picker = frameDoc.createElement("div");
        picker.className = "entry-mode-picker";
        picker.dataset.entryMode = "";
        picker.innerHTML = '<span id="entry-mode-label">Tipo de entrada</span>'
            + '<div class="segmented" role="radiogroup" aria-labelledby="entry-mode-label">'
            + '<label><input type="radio" name="entry_mode" value="own">Vehículo propio</label>'
            + '<label><input type="radio" name="entry_mode" value="external">Acceso externo</label></div>'
            + '<small data-entry-mode-copy></small>';
        frameDoc.querySelector("main.page").prepend(picker);
        const [ownChoice, externalChoice] = picker.querySelectorAll("input");
        const render = () => {
            own.hidden = externalChoice.checked;
            external.hidden = !externalChoice.checked;
            picker.querySelector("[data-entry-mode-copy]").textContent = externalChoice.checked
                ? "Proveedores, visitas o fletes: personas o vehículos que no son de la empresa."
                : "Elegí el vehículo de la empresa que regresó.";
        };
        picker.addEventListener("change", render);
        // Un acceso externo que no se guardó vuelve con sus errores: se muestra esa sección y el primer campo a corregir.
        (external.querySelector(".errorlist") ? externalChoice : ownChoice).checked = true;
        render();
        if (!externalChoice.checked) return;
        const control = 'input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled])';
        const invalid = external.querySelector(`[aria-invalid="true"]:is(${control})`)
            || Array.from(external.querySelectorAll(".field .errorlist"), (list) => list.closest(".field").querySelector(control)).find(Boolean)
            || external.querySelector(control);
        if (!invalid) return;
        invalid.focus();
        // El combo abre sus opciones al recibir foco y taparían el error: se cierran hasta que escriba o las pida.
        const options = invalid.closest(".app-combo")?.querySelector('[role="listbox"]');
        if (options) {
            options.hidden = true;
            invalid.setAttribute("aria-expanded", "false");
            invalid.removeAttribute("aria-activedescendant");
        }
    };

    const frameOutcome = (frameDoc, frameLocation, submitted) => {
        const main = frameDoc.querySelector("main.page");
        if (!main) {
            if (frameDoc.querySelector(".login-shell")) return { saved: false, message: "La sesión se cerró. Volvé a ingresar para guardar los cambios." };
            const text = cleanText(frameDoc.querySelector("h1") || frameDoc.body).slice(0, 240);
            return { saved: false, goBack: true, message: `No se guardaron los cambios. ${text || "La aplicación respondió de forma inesperada."}` };
        }
        if (frameDoc.querySelector(".errorlist")) return { saved: false, message: "No se guardaron los cambios. Revisá los datos marcados." };
        const errors = pageErrors(frameDoc);
        if (errors.length) return { saved: false, message: `No se guardaron los cambios. ${errors[0]}` };
        const withoutHash = (href) => href.split("#")[0];
        const redirected = withoutHash(frameLocation.href) !== withoutHash(submitted);
        const confirmed = frameDoc.querySelector("[data-flash-message].success, [data-flash-message].info");
        if (redirected || confirmed) return { saved: true };
        return { saved: false, message: "No se pudo confirmar el guardado. Revisá el formulario antes de cerrar." };
    };

    const openFormDialog = (url, opener) => {
        const dialog = element("dialog", "app-dialog app-form-dialog");
        const headerBar = element("header", "app-form-dialog-header");
        const title = element("h2", "", cleanText(opener) || "Registrar");
        title.id = `dialog-title-${++sequence}`;
        dialog.setAttribute("aria-labelledby", title.id);
        const close = element("button", "dialog-close-button", "×");
        close.type = "button";
        close.setAttribute("aria-label", "Cerrar");
        headerBar.append(title, close);
        const alert = element("div", "alert error");
        alert.setAttribute("role", "alert");
        alert.hidden = true;
        const frame = element("iframe", "app-form-frame");
        frame.title = title.textContent;
        const frameBody = element("div", "app-form-dialog-body");
        const loading = element("div", "app-form-loading");
        loading.setAttribute("role", "status");
        const spinner = element("span", "loading-spinner");
        spinner.setAttribute("aria-hidden", "true");
        const loadingText = element("span", "", "Cargando formulario…");
        loading.append(spinner, loadingText);
        frameBody.append(loading, frame);
        let loadingTimer;
        let loadingShowTimer;
        // El aviso de carga sólo aparece si de verdad tarda: si el formulario llega
        // enseguida, mostrarlo un instante y sacarlo se ve como un parpadeo.
        const setLoading = (busy, text = "Cargando formulario…") => {
            clearTimeout(loadingTimer);
            clearTimeout(loadingShowTimer);
            frameBody.classList.toggle("is-loading", busy);
            frame.setAttribute("aria-busy", String(busy));
            frame.inert = busy;
            loadingText.textContent = text;
            loading.hidden = true;
            if (busy) {
                loadingShowTimer = setTimeout(() => { loading.hidden = false; }, 300);
                loadingTimer = setTimeout(() => {
                    loadingText.textContent = "Está tardando más de lo habitual. Esperá un momento; podés cerrar esta ventana si lo necesitás.";
                }, 20000);
            }
        };
        // Cada formulario recuerda su alto: la ventana abre con el tamaño final en vez
        // de crecer cuando llega el contenido.
        const sizeKey = `futuro-alto-formulario:${url.pathname}`;
        const rememberedHeight = (() => { try { return Number(window.localStorage.getItem(sizeKey)) || 0; } catch { return 0; } })();
        if (rememberedHeight) frame.style.height = `${Math.min(rememberedHeight, window.innerHeight - 120)}px`;
        let submitted = null;
        let keepAlert = false;
        let sizeObserver = null;
        let resizeTicket = 0;
        const showAlert = (text) => { alert.replaceChildren(element("p", "", text)); alert.hidden = false; };
        const fitNow = () => {
            const main = frame.contentDocument?.querySelector("main.page");
            if (!main || !dialog.open) return;
            // Todos los formularios comparten el ancho del CSS; medir tablas de ancho 100% lo agrandaba sin fin.
            const alertHeight = alert.hidden ? 0 : alert.getBoundingClientRect().height + 12;
            const available = window.innerHeight - 40 - headerBar.getBoundingClientRect().height - alertHeight - 2;
            const natural = Math.ceil(main.getBoundingClientRect().height);
            frame.style.height = `${Math.max(1, Math.min(natural, available))}px`;
            try { if (natural > 40) window.localStorage.setItem(sizeKey, String(natural)); } catch { /* sin almacenamiento */ }
        };
        const fitContent = () => {
            cancelAnimationFrame(resizeTicket);
            resizeTicket = requestAnimationFrame(fitNow);
        };
        window.addEventListener("resize", fitContent);
        frame.addEventListener("load", () => {
            sizeObserver?.disconnect();
            const frameDoc = frame.contentDocument;
            const frameWindow = frame.contentWindow;
            if (!frameDoc || !frameWindow) {
                setLoading(false);
                showAlert("No se pudo cargar el formulario. Cerrá esta ventana y volvé a abrirlo.");
                return;
            }
            if (frameDoc.URL === "about:blank") return;
            const theme = doc.documentElement.dataset.theme;
            if (theme === "dark") frameDoc.documentElement.dataset.theme = "dark";
            else delete frameDoc.documentElement.dataset.theme;
            frameWindow.FuturoTheme?.apply(theme === "dark" ? "dark" : "light");
            if (submitted) {
                const outcome = frameOutcome(frameDoc, frameWindow.location, submitted);
                submitted = null;
                if (outcome.saved) {
                    stashFlash(collectFlash(frameDoc).filter((item) => item.tone !== "error"));
                    preserveScroll();
                    dialog.close("saved");
                    window.location.reload();
                    return;
                }
                showAlert(outcome.message);
                if (outcome.goBack) { keepAlert = true; frameWindow.history.back(); return; }
            } else if (!keepAlert) {
                alert.hidden = true;
            }
            keepAlert = false;
            frameDoc.documentElement.classList.add("embedded-form");
            title.textContent = cleanText(frameDoc.querySelector("h1")) || title.textContent;
            frame.title = title.textContent;
            setupEntryMode(frameDoc);
            // Primero el tamaño final y recién después se muestra el contenido.
            fitNow();
            setLoading(false);
            // Chromium ignora autofocus dentro de iframes: se aplica a mano si no hay errores que enfocar.
            const autofocus = frameDoc.querySelector("main.page [autofocus]:not([disabled])");
            if (autofocus && !frameDoc.querySelector(".errorlist") && !autofocus.closest(".app-combo, [hidden]")) autofocus.focus({ preventScroll: true });
            const main = frameDoc.querySelector("main.page");
            if (main && "ResizeObserver" in window) {
                sizeObserver = new ResizeObserver(fitContent);
                sizeObserver.observe(main);
                frameDoc.addEventListener("app:content-updated", fitContent);
            } else if (!main) {
                frame.style.height = "50vh";
            }
            fitContent();
            frameDoc.addEventListener("submit", (event) => {
                const form = event.target;
                if (event.defaultPrevented || !(form instanceof frameWindow.HTMLFormElement) || form.method.toLowerCase() !== "post") return;
                submitted = new URL(form.action || frameDoc.location.href, frameDoc.location.href).href;
                alert.hidden = true;
                setLoading(true, "Guardando…");
            });
            frameDoc.addEventListener("keydown", (event) => {
                if (event.key === "Escape" && !event.defaultPrevented && !frameDoc.querySelector("dialog[open]")) dialog.close();
            });
            frameDoc.addEventListener("click", (event) => {
                const link = event.target.closest("a[href]");
                if (!link) return;
                if (link.hasAttribute("data-dialog-close") || cleanText(link) === "Volver") { event.preventDefault(); dialog.close(); return; }
                const destination = new URL(link.href, frameDoc.location.href);
                if (shouldOpen(destination)) { event.preventDefault(); setLoading(true); frame.src = destination.href; }
            }, true);
        });
        frame.addEventListener("error", () => {
            setLoading(false);
            showAlert("No se pudo cargar el formulario. Cerrá esta ventana y volvé a abrirlo.");
        });
        setLoading(true);
        frame.src = url.href;
        dialog.append(headerBar, alert, frameBody);
        close.addEventListener("click", () => dialog.close());
        dialog.addEventListener("close", () => {
            clearTimeout(loadingTimer);
            clearTimeout(loadingShowTimer);
            sizeObserver?.disconnect();
            cancelAnimationFrame(resizeTicket);
            window.removeEventListener("resize", fitContent);
            dialog.remove();
            if (opener?.isConnected) opener.focus({ preventScroll: true });
        });
        doc.body.append(dialog);
        dialog.showModal();
    };

    if (isTop) {
        doc.addEventListener("click", (event) => {
            const link = event.target.closest("a[href]");
            if (!link || event.defaultPrevented || link.target === "_blank" || event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
            const url = new URL(link.href, window.location.href);
            if (!shouldOpen(url)) return;
            event.preventDefault();
            const owner = link.closest(".row-menu-panel")?._menuOwner;
            closeFloatingMenus();
            openFormDialog(url, owner?.querySelector("summary") || link);
        });
    }

    /* Formularios POST: evita envíos dobles y muestra que se está procesando. */
    const initializeChips = (root = doc) => {
        const restrictCode = (input) => {
            input.addEventListener("keydown", event => {
                if (event.key.length === 1 && /[\s,]/.test(event.key)) event.preventDefault();
            });
            input.addEventListener("input", () => { input.value = input.value.replace(/[\s,]/g, ""); });
            input.addEventListener("paste", event => {
                event.preventDefault();
                const text = event.clipboardData.getData("text").replace(/[\s,]/g, "");
                input.setRangeText(text, input.selectionStart, input.selectionEnd, "end");
                input.dispatchEvent(new Event("input", {bubbles: true}));
            });
        };
        root.querySelectorAll("[data-remit-search]").forEach(input => {
            if (input.dataset.codeReady) return;
            input.dataset.codeReady = "1";
            restrictCode(input);
        });
        root.querySelectorAll("[data-chips]").forEach(source => {
            if (source.dataset.chipsReady) return;
            source.dataset.chipsReady = "1";
            const remits = source.dataset.chips === "remits";
            let values;
            try { values = source.value.trim().startsWith("[") ? JSON.parse(source.value) : source.value.split(/\r?\n/); }
            catch { values = [source.value]; }
            if (!Array.isArray(values) || values.some(value => typeof value !== "string")) values = [];
            values = values.filter(value => value.trim());
            const wrapper = document.createElement("span"); wrapper.className = "chips-field-wrapper";
            const box = document.createElement("span"); box.className = "chips-control";
            const list = document.createElement("span"); list.className = "chips-list";
            const row = document.createElement("span"); row.className = "chips-entry";
            const editor = document.createElement("input"); editor.type = "text";
            editor.id = `${source.id}-chip-editor`; editor.autocomplete = "off";
            const label = source.closest("label")?.querySelector("span")?.textContent || source.name;
            editor.setAttribute("aria-label", `Agregar ${label}`);
            const required = source.required; source.required = false; source.hidden = true;
            editor.maxLength = remits ? 80 : 160;
            const add = document.createElement("button"); add.type = "button";
            add.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M5 12h14"/><path d="M12 5v14"/></svg>';
            add.className = "chips-add-button";
            add.setAttribute("aria-label", `Agregar ${label}`);
            const message = document.createElement("span"); message.className = "chips-message"; message.setAttribute("aria-live", "polite");
            source.after(wrapper); wrapper.append(box, add, message); box.append(list, row); row.append(editor);
            if (source.dataset.suggestions) {
                editor.dataset.suggestions = source.dataset.suggestions;
                // Instalar primero el selector compartido: Enter selecciona la sugerencia
                // antes de que el manejador de chips confirme el texto seleccionado.
                window.FuturoControls?.initialize(box);
            }
            if (remits) restrictCode(editor);
            const sync = (notify = true) => {
                source.value = JSON.stringify(values);
                list.replaceChildren();
                values.forEach((value, index) => {
                    const chip = document.createElement("span"); chip.className = "value-chip";
                    const text = document.createElement("span"); text.textContent = value;
                    const remove = document.createElement("button"); remove.type = "button";
                    remove.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M7 7l10 10M17 7 7 17"/></svg>';
                    remove.setAttribute("aria-label", `Quitar ${value}`);
                    remove.addEventListener("click", () => { values.splice(index, 1); editor.hidden = false; message.textContent = ""; sync(); editor.focus(); });
                    chip.append(text, remove); list.append(chip);
                });
                box.classList.toggle("has-chips", values.length > 0);
                // La última burbuja siempre a la vista: el renglón se corre hacia el costado.
                requestAnimationFrame(() => { list.scrollLeft = list.scrollWidth; });
                add.disabled = remits && values.length >= 10;
                editor.disabled = add.disabled;
                editor.required = required && !values.length;
                if (notify) source.dispatchEvent(new Event("change", {bubbles: true}));
            };
            // Tocar la caja (fuera de una burbuja) abre el campo para escribir.
            box.addEventListener("click", (event) => { if (!event.target.closest("button, input")) editor.focus(); });
            const commit = () => {
                if (editor.hidden) { editor.hidden = false; editor.focus(); return true; }
                if (!editor.value.trim() && doc.activeElement !== editor) { editor.focus(); return true; }
                const value = remits ? editor.value.toUpperCase() : editor.value.trim().replace(/\s+/g, " ");
                if (!value) return true;
                if (remits && (values.length >= 10 || value.length > 80 || /[\s,]/.test(value))) { message.textContent = "Hasta 10 remitos, sin espacios ni comas."; return false; }
                if (!values.includes(value)) values.push(value);
                editor.value = ""; message.textContent = ""; sync();
                // Seguir escribiendo en el mismo campo, salvo que se haya abierto un
                // diálogo encima (por ejemplo, la carga de peaje).
                if (!editor.disabled && !document.querySelector("dialog[open]")) editor.focus();
                return true;
            };
            editor.addEventListener("keydown", event => { if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); commit(); } });
            add.addEventListener("click", commit);
            source.form?.addEventListener("submit", event => {
                if (!editor.hidden && editor.value && !commit()) { event.preventDefault(); event.stopImmediatePropagation(); }
            }, true);
            sync(false);
        });
    };

    const initializeStatusForms = (root = doc) => {
        root.querySelectorAll("form.status-toggle-form").forEach((form) => {
            if (form.dataset.scrollReady === "true") return;
            form.dataset.scrollReady = "true";
            form.addEventListener("submit", preserveScroll);
        });
    };
    const processingLabel = (control, original) => control.dataset.processingLabel
        || (original.startsWith("Eliminar") ? "Eliminando…"
            : original.startsWith("Registrar") ? "Registrando…"
                : original.startsWith("Guardar") ? "Guardando…"
                    : "Procesando…");
    const initializePostForms = (root = doc) => {
        root.querySelectorAll('form[method="post"]').forEach((form) => {
            if (form.dataset.submitReady === "true") return;
            form.dataset.submitReady = "true";
            form.addEventListener("submit", (event) => {
                if (event.defaultPrevented) return;
                if (form.dataset.submitting === "true") { event.preventDefault(); return; }
                form.dataset.submitting = "true";
                form.setAttribute("aria-busy", "true");
                form.classList.add("is-submitting");
                const submitter = event.submitter;
                if (submitter?.name) {
                    const value = element("input");
                    value.type = "hidden";
                    value.name = submitter.name;
                    value.value = submitter.value;
                    value.dataset.submitterValue = "true";
                    form.appendChild(value);
                }
                form.querySelectorAll('button[type="submit"], input[type="submit"], button:not([type])').forEach((control) => {
                    if (control.dataset.originalLabel === undefined) {
                        control.dataset.originalLabel = control.tagName === "INPUT" ? control.value : control.textContent.trim();
                    }
                    const label = processingLabel(control, control.dataset.originalLabel);
                    if (control.tagName === "INPUT") control.value = label;
                    else control.textContent = label;
                    control.disabled = true;
                });
            });
        });
    };
    const resetPostFormState = (form) => {
        delete form.dataset.submitting;
        form.removeAttribute("aria-busy");
        form.classList.remove("is-submitting");
        form.querySelectorAll('[data-submitter-value="true"]').forEach((control) => control.remove());
        form.querySelectorAll('button[type="submit"], input[type="submit"], button:not([type])').forEach((control) => {
            control.disabled = false;
            if (!control.dataset.originalLabel) return;
            if (control.tagName === "INPUT") control.value = control.dataset.originalLabel;
            else { control.textContent = control.dataset.originalLabel; delete control.dataset.iconReady; }
        });
        decorateActionIcons(form);
    };
    window.addEventListener("pageshow", () => doc.querySelectorAll('form[data-submitting="true"]').forEach(resetPostFormState));

    /* Contador de caracteres para campos con límite. */
    const counterInputTypes = new Set(["text", "email", "tel", "url"]);
    const initializeCharCounters = (root = doc) => {
        root.querySelectorAll("input[maxlength], textarea[maxlength], input[data-maxlength], textarea[data-maxlength]").forEach((control) => {
            if (control.dataset.counterReady || control.dataset.counter === "off") return;
            if (control.tagName === "INPUT" && !counterInputTypes.has(control.type)) return;
            if (control.closest(".filter-form, form.filters, [data-no-counter]")) return;
            const max = Number(control.getAttribute("maxlength") || control.dataset.maxlength);
            if (!(max > 0)) return;
            control.dataset.counterReady = "true";
            const counter = element("small", "char-counter");
            counter.id = `char-counter-${++sequence}`;
            (control.closest(".app-combo") || control).after(counter);
            control.setAttribute("aria-describedby", [control.getAttribute("aria-describedby"), counter.id].filter(Boolean).join(" "));
            const always = control.dataset.counter === "always" || (control.tagName === "TEXTAREA" && max <= 1000);
            let announced = false;
            const update = () => {
                const length = control.value.length;
                counter.hidden = !always && length < max * 0.8;
                counter.textContent = `${length} / ${max}`;
                counter.setAttribute("aria-label", `${length} de ${max} caracteres`);
                counter.classList.toggle("is-near", length >= max * 0.9 && length <= max);
                counter.classList.toggle("is-over", length > max);
                if (length >= max && !announced) {
                    announce(length > max ? `Superaste el máximo de ${max} caracteres.` : `Llegaste al máximo de ${max} caracteres.`);
                    announced = true;
                } else if (length < max) {
                    announced = false;
                }
            };
            control.addEventListener("input", update);
            update();
        });
    };

    /* Menús desplegables: cabecera y acciones por fila (flotan sobre la interfaz). */
    const menuCloseDelayMs = 400;
    const menuSelector = "details.header-menu, details.nav-menu, details.row-menu";
    const panelSelector = ".menu-panel, .row-menu-panel";
    const isInlineMenu = (menu) => compactNav.matches && Boolean(menu.closest("[data-nav]"));
    const menuPanel = (menu) => menu._floatingPanel || menu.querySelector(panelSelector);
    function resetFloatingMenu(menu) {
        const panel = menuPanel(menu);
        if (!panel) return;
        if (panel.parentElement !== menu) menu.appendChild(panel);
        panel.classList.remove("row-menu-panel-floating", "header-menu-panel-floating");
        ["left", "right", "top", "bottom", "visibility"].forEach((property) => panel.style.removeProperty(property));
        menu.classList.remove("opens-up");
    }
    const placeFloatingMenu = (menu) => {
        const trigger = menu.querySelector("summary");
        const panel = menuPanel(menu);
        if (!trigger || !panel) return;
        const focused = panel.contains(doc.activeElement) ? doc.activeElement : null;
        doc.body.appendChild(panel);
        panel.classList.add(menu.classList.contains("row-menu") ? "row-menu-panel-floating" : "header-menu-panel-floating");
        Object.assign(panel.style, { visibility: "hidden", left: "0px", right: "auto", top: "0px", bottom: "auto" });
        const triggerRect = trigger.getBoundingClientRect();
        const width = panel.offsetWidth;
        const height = panel.offsetHeight;
        const gap = 8;
        const spaceBelow = window.innerHeight - triggerRect.bottom;
        const opensUp = spaceBelow < height + gap + 6 && triggerRect.top > spaceBelow;
        const preferredLeft = menu.classList.contains("nav-menu") ? triggerRect.left : triggerRect.right - width;
        const left = Math.min(Math.max(gap, preferredLeft), Math.max(gap, window.innerWidth - width - gap));
        const top = opensUp ? triggerRect.top - height - 6 : triggerRect.bottom + 6;
        menu.classList.toggle("opens-up", opensUp);
        panel.dataset.direction = opensUp ? "up" : "down";
        panel.style.left = `${left}px`;
        panel.style.top = `${Math.min(Math.max(gap, top), Math.max(gap, window.innerHeight - height - gap))}px`;
        panel.style.visibility = "visible";
        focused?.focus({ preventScroll: true });
    };
    const closeFloatingMenus = () => {
        doc.querySelectorAll(menuSelector).forEach((menu) => {
            if (!menu.open || isInlineMenu(menu)) return;
            menu.open = false;
            resetFloatingMenu(menu);
        });
        doc.querySelectorAll("body > .row-menu-panel-floating, body > .header-menu-panel-floating").forEach((panel) => {
            if (!panel._menuOwner?.isConnected) panel.remove();
        });
    };
    const initializeMenus = (root = doc) => {
        doc.querySelectorAll("body > .row-menu-panel-floating, body > .header-menu-panel-floating").forEach((panel) => {
            if (!panel._menuOwner?.isConnected) panel.remove();
        });
        root.querySelectorAll(menuSelector).forEach((menu) => {
            if (menu.dataset.menuReady === "true") return;
            menu.dataset.menuReady = "true";
            const panel = menu.querySelector(panelSelector);
            const trigger = menu.querySelector("summary");
            let closeTimer = null;
            if (panel) {
                menu._floatingPanel = panel;
                panel._menuOwner = menu;
                panel.id = panel.id || `app-menu-${++sequence}`;
                trigger?.setAttribute("aria-controls", panel.id);
            }
            trigger?.setAttribute("aria-expanded", String(menu.open));
            const cancelClose = () => { window.clearTimeout(closeTimer); closeTimer = null; };
            const scheduleClose = () => {
                if (isInlineMenu(menu) || panel?.contains(doc.activeElement) || doc.querySelector("dialog[open]")) return;
                cancelClose();
                closeTimer = window.setTimeout(() => { menu.open = false; }, menuCloseDelayMs);
            };
            panel?.addEventListener("mouseenter", cancelClose);
            panel?.addEventListener("mouseleave", scheduleClose);
            panel?.addEventListener("focusin", cancelClose);
            menu.addEventListener("mouseenter", cancelClose);
            menu.addEventListener("mouseleave", scheduleClose);
            menu.addEventListener("toggle", () => {
                trigger?.setAttribute("aria-expanded", String(menu.open));
                if (isInlineMenu(menu)) return;
                if (!menu.open) { resetFloatingMenu(menu); return; }
                doc.querySelectorAll(menuSelector).forEach((other) => {
                    if (other !== menu && other.open && !isInlineMenu(other)) other.open = false;
                });
                placeFloatingMenu(menu);
            });
        });
    };
    window.addEventListener("resize", closeFloatingMenus);
    window.addEventListener("scroll", (event) => {
        if (event.target instanceof Element && event.target.closest(`${panelSelector}, [data-nav]`)) return;
        closeFloatingMenus();
    }, true);
    doc.addEventListener("pointerdown", (event) => {
        doc.querySelectorAll(menuSelector).forEach((menu) => {
            if (!menu.open || isInlineMenu(menu) || menu.contains(event.target) || menu._floatingPanel?.contains(event.target)) return;
            menu.open = false;
        });
    });
    doc.addEventListener("keydown", (event) => {
        if (!(event.target instanceof Element)) return;
        const menu = event.target.closest(menuSelector) || event.target.closest(panelSelector)?._menuOwner;
        if (!menu || isInlineMenu(menu)) return;
        const trigger = menu.querySelector("summary");
        const actions = focusables(menuPanel(menu) || menu).filter((node) => node.tagName !== "SUMMARY");
        const index = actions.indexOf(doc.activeElement);
        const focusAt = (position) => window.requestAnimationFrame(() => actions[position]?.focus({ preventScroll: true }));
        if (event.key === "Escape" && menu.open) {
            event.preventDefault();
            menu.open = false;
            trigger?.focus({ preventScroll: true });
        } else if ((event.key === "ArrowDown" || event.key === "ArrowUp") && (actions.length || !menu.open)) {
            event.preventDefault();
            const opening = !menu.open;
            menu.open = true;
            const list = opening ? focusables(menuPanel(menu)).filter((node) => node.tagName !== "SUMMARY") : actions;
            const next = event.key === "ArrowDown" ? (index + 1) % list.length : (index <= 0 ? list.length - 1 : index - 1);
            window.requestAnimationFrame(() => list[next]?.focus({ preventScroll: true }));
        } else if ((event.key === "Home" || event.key === "End") && menu.open && index >= 0) {
            event.preventDefault();
            focusAt(event.key === "Home" ? 0 : actions.length - 1);
        } else if (event.key === "Tab" && menu.open) {
            if (doc.activeElement === trigger && !event.shiftKey && actions.length) {
                event.preventDefault();
                actions[0].focus({ preventScroll: true });
            } else if (index === 0 && event.shiftKey) {
                event.preventDefault();
                menu.open = false;
                trigger?.focus({ preventScroll: true });
            } else if (index === actions.length - 1 && !event.shiftKey) {
                event.preventDefault();
                menu.open = false;
                trigger?.focus({ preventScroll: true });
            }
        }
    });
    compactNav.addEventListener("change", syncNavMode);

    /* Tablas: región desplazable accesible y orden por columna. */
    const markScrollable = (wrapper) => {
        if (wrapper.scrollWidth > wrapper.clientWidth + 1) {
            wrapper.tabIndex = 0;
            wrapper.setAttribute("role", "region");
            wrapper.setAttribute("aria-label", wrapper.dataset.label || "Tabla con desplazamiento horizontal");
        } else {
            wrapper.removeAttribute("tabindex");
            wrapper.removeAttribute("role");
            wrapper.removeAttribute("aria-label");
        }
    };
    const tableObserver = "ResizeObserver" in window ? new ResizeObserver((entries) => entries.forEach((entry) => markScrollable(entry.target))) : null;
    const initializeTableAccessibility = (root = doc) => {
        root.querySelectorAll(".table-wrap").forEach((wrapper) => {
            markScrollable(wrapper);
            tableObserver?.observe(wrapper);
        });
        root.querySelectorAll("[data-attendance-employee-detail]").forEach((detail) => {
            detail.inert = detail.getAttribute("aria-hidden") === "true";
        });
    };
    if (!tableObserver) window.addEventListener("resize", () => doc.querySelectorAll(".table-wrap").forEach(markScrollable));

    const initializeSortableTables = (root = doc) => {
        root.querySelectorAll("[data-sort-table]").forEach((table) => {
            if (table.dataset.sortReady === "true") return;
            table.dataset.sortReady = "true";
            const tbody = table.tBodies[0];
            if (!tbody) return;
            const buttons = table.querySelectorAll("[data-sort-key]");
            const rowValue = (row, key) => row.dataset[`sort${key.charAt(0).toUpperCase()}${key.slice(1)}`] ?? "";
            const byName = (rowA, rowB) => rowValue(rowA, "name").localeCompare(rowValue(rowB, "name"), "es", { numeric: true, sensitivity: "base" });
            const compareRows = (key, type, direction) => (rowA, rowB) => {
                const rawA = rowValue(rowA, key);
                const rawB = rowValue(rowB, key);
                if (rawA === "" && rawB === "") return byName(rowA, rowB);
                if (rawA === "") return 1;
                if (rawB === "") return -1;
                const result = (type === "number" ? Number(rawA) - Number(rawB) : rawA.localeCompare(rawB, "es", { numeric: true, sensitivity: "base" })) || byName(rowA, rowB);
                return direction === "desc" ? -result : result;
            };
            buttons.forEach((button) => {
                button.addEventListener("click", () => {
                    const direction = button.dataset.direction === "asc" ? "desc" : "asc";
                    const rows = Array.from(tbody.rows).sort(compareRows(button.dataset.sortKey, button.dataset.sortType || "text", direction));
                    buttons.forEach((other) => {
                        const indicator = other.querySelector("[data-sort-indicator]");
                        if (other === button) {
                            other.dataset.direction = direction;
                            other.closest("th")?.setAttribute("aria-sort", direction === "asc" ? "ascending" : "descending");
                            if (indicator) indicator.textContent = direction === "asc" ? "↑" : "↓";
                        } else {
                            delete other.dataset.direction;
                            other.closest("th")?.removeAttribute("aria-sort");
                            if (indicator) indicator.textContent = "↕";
                        }
                    });
                    const render = () => rows.forEach((row) => tbody.appendChild(row));
                    if (reduceMotion.matches) { render(); return; }
                    tbody.classList.remove("sorting-in");
                    tbody.classList.add("sorting-out");
                    window.setTimeout(() => {
                        render();
                        tbody.classList.replace("sorting-out", "sorting-in");
                        window.setTimeout(() => tbody.classList.remove("sorting-in"), 280);
                    }, 140);
                });
            });
        });
    };

    /* Selector múltiple con casillas y enlaces que copian los filtros. */
    const syncQueryLinks = (form) => {
        if (!(form instanceof HTMLFormElement)) return;
        form.querySelectorAll("a[data-sync-query]").forEach((link) => {
            const url = new URL(link.href, window.location.href);
            url.search = new URLSearchParams(new FormData(form)).toString();
            link.href = url.href;
        });
    };
    const exportUrlFromControl = (control, format = "") => {
        const form = control.closest("form");
        const source = control.dataset.printSource || form?.action || control.getAttribute("href") || window.location.href;
        const url = new URL(source, window.location.href);
        const params = form ? new URLSearchParams(new FormData(form)) : new URLSearchParams(url.search);
        if (format) params.set("format", format);
        url.search = params.toString();
        return url;
    };
    const printHtmlFallback = (html) => {
        const popup = window.open("", "_blank");
        if (!popup) throw new Error("No se pudo abrir la ventana de impresión.");
        popup.document.open();
        popup.document.write(html);
        popup.document.close();
        popup.addEventListener("load", () => {
            popup.focus();
            popup.print();
        }, { once: true });
    };
    const printReport = async (button) => {
        if (button.disabled) return;
        const previous = button.innerHTML;
        button.disabled = true;
        button.setAttribute("aria-busy", "true");
        button.textContent = "Preparando…";
        try {
            const response = await fetch(exportUrlFromControl(button, "print").href, {
                credentials: "same-origin",
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            if (!response.ok) throw new Error(statusMessage(response.status));
            const contentType = response.headers.get("content-type") || "";
            if (!contentType.includes("text/html")) throw new Error("La versión imprimible no está disponible.");
            const html = await response.text();
            const result = window.desktopApp?.printHtml ? await window.desktopApp.printHtml(html) : printHtmlFallback(html);
            showFeedback(result?.cancelled ? "Impresión cancelada." : "Reporte enviado a impresión.", { tone: result?.cancelled ? "info" : "success" });
        } catch (failure) {
            showFeedback(failure?.message || "No se pudo imprimir el reporte.", { tone: "error" });
        } finally {
            button.disabled = false;
            button.removeAttribute("aria-busy");
            button.innerHTML = previous;
        }
    };
    const normalize = (value) => value.normalize('NFKD').replace(/\p{M}/gu, '').toLocaleLowerCase().replace(/[.,\-_]+/g, ' ').replace(/\s+/g, ' ').trim();
    const pickerRoot = (node) => (node instanceof Element ? node.closest("[data-check-picker]") : null);
    const pickerBoxes = (root) => Array.from(root.querySelectorAll('[data-check-picker-option] input[type="checkbox"]'));
    const pickerSelection = (root) => pickerBoxes(root).filter((box) => box.checked).map((box) => box.value).join(",");
    const refreshPicker = (root) => {
        const checked = pickerBoxes(root).filter((box) => box.checked);
        const all = root.querySelector("[data-check-picker-all]");
        if (all) all.checked = !checked.length;
        const summary = root.querySelector("[data-check-picker-summary]");
        if (summary) {
            summary.textContent = !checked.length ? (root.dataset.allLabel || "Todos")
                : checked.length === 1 ? cleanText(checked[0].closest("label")) : `${checked.length} ${root.dataset.plural || "seleccionados"}`;
        }
        syncQueryLinks(root.closest("form"));
    };
    doc.addEventListener("change", (event) => {
        const root = pickerRoot(event.target);
        if (!root) return;
        if (event.target.matches("[data-check-picker-all]")) pickerBoxes(root).forEach((box) => { box.checked = false; });
        refreshPicker(root);
    });
    doc.addEventListener("input", (event) => {
        const root = pickerRoot(event.target);
        if (!root || !event.target.matches("[data-check-picker-search]")) return;
        const query = normalize(event.target.value);
        let visible = 0;
        root.querySelectorAll("[data-check-picker-option]").forEach((option) => {
            option.hidden = Boolean(query) && !normalize(option.textContent).includes(query);
            if (!option.hidden) visible += 1;
        });
        const empty = root.querySelector("[data-check-picker-no-match]");
        if (empty) empty.hidden = visible > 0;
    });
    doc.addEventListener("keydown", (event) => {
        const root = pickerRoot(event.target);
        if (!root) return;
        if (event.key === "Enter" && event.target.matches("[data-check-picker-search]")) event.preventDefault();
        if (event.key === "Escape") {
            event.preventDefault();
            const initial = (root.dataset.openedWith || "").split(",");
            pickerBoxes(root).forEach((box) => { box.checked = initial.includes(box.value); });
            refreshPicker(root);
            const details = root.querySelector("details");
            if (details) details.open = false;
            root.querySelector("summary")?.focus();
        }
    });
    doc.addEventListener("click", (event) => {
        const button = event.target.closest?.("[data-check-picker-clear], [data-check-picker-apply]");
        const root = pickerRoot(event.target);
        if (button && root) {
            if (button.matches("[data-check-picker-clear]")) { pickerBoxes(root).forEach((box) => { box.checked = false; }); refreshPicker(root); }
            else { const details = root.querySelector("details"); if (details) details.open = false; }
        }
        doc.querySelectorAll("[data-check-picker] details[open]").forEach((details) => {
            if (!details.contains(event.target)) details.open = false;
        });
    });
    doc.addEventListener("toggle", (event) => {
        const root = pickerRoot(event.target);
        if (!root || event.target.tagName !== "DETAILS") return;
        if (event.target.open) {
            root.dataset.openedWith = pickerSelection(root);
            root.querySelector("[data-check-picker-search]")?.focus();
        } else if (pickerSelection(root) !== (root.dataset.openedWith || "")) {
            root.dataset.openedWith = pickerSelection(root);
            root.closest("form")?.requestSubmit();
        }
    }, true);

    doc.addEventListener("click", (event) => {
        const exportLink = event.target.closest?.("a[data-export-link]");
        if (exportLink) syncQueryLinks(exportLink.closest("form"));
        const printButton = event.target.closest?.("[data-print-report]");
        if (!printButton) return;
        event.preventDefault();
        syncQueryLinks(printButton.closest("form"));
        printReport(printButton);
    });

    /* Pestañas en la misma página. */
    const selectTab = (tab, focus = false) => {
        const list = tab.closest("[data-tabs]");
        list.querySelectorAll('[role="tab"]').forEach((item) => {
            const selected = item === tab;
            item.setAttribute("aria-selected", String(selected));
            item.tabIndex = selected ? 0 : -1;
            const panel = doc.getElementById(item.getAttribute("aria-controls"));
            if (panel) panel.hidden = !selected;
        });
        if (focus) tab.focus();
    };
    const initializeTabs = (root = doc) => {
        root.querySelectorAll("[data-tabs]").forEach((list) => {
            if (list.dataset.tabsReady === "true") return;
            list.dataset.tabsReady = "true";
            const tabs = Array.from(list.querySelectorAll('[role="tab"]'));
            const current = tabs.find((tab) => tab.getAttribute("aria-selected") === "true") || tabs[0];
            if (current) selectTab(current);
        });
    };
    doc.addEventListener("click", (event) => {
        const tab = event.target.closest?.('[data-tabs] [role="tab"]');
        if (tab) selectTab(tab);
    });
    doc.addEventListener("keydown", (event) => {
        const tab = event.target.closest?.('[data-tabs] [role="tab"]');
        if (!tab || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const tabs = Array.from(tab.closest("[data-tabs]").querySelectorAll('[role="tab"]'));
        const index = tabs.indexOf(tab);
        const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1
            : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        selectTab(tabs[next], true);
    });

    /* Filtros automáticos: las búsquedas GET actualizan la pantalla sin recargar. */
    const isLiveFilterForm = (form) => {
        if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "get") return false;
        const action = new URL(form.action || window.location.href, window.location.href);
        const isFilter = form.matches(".filters, .filter-form") || Boolean(form.closest(".filters"));
        return isFilter && !action.pathname.includes("exportar");
    };
    const initializeAutomaticFilterForms = (root = doc) => {
        root.querySelectorAll("form.filters, form.filter-form, .filters form").forEach((form) => {
            if (!isLiveFilterForm(form) || form.dataset.autoFilterReady === "true") return;
            form.dataset.autoFilterReady = "true";
            form.classList.add("is-auto-filter");
            form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((control) => { control.hidden = true; });
            syncQueryLinks(form);
        });
    };

    /* Íconos en los botones de acción (menús ⋮, filas y cabeceras), según su texto.
       Los dibujos vienen de <template id="action-icons"> (flota_icons.py). */
    const actionIconRules = [
        [/^(editar|corregir)/, "editar"],
        [/^(eliminar|borrar)/, "eliminar"],
        [/^(registrar entrada|entrada$|cerrar entrada)/, "entrada"],
        [/^(registrar salida|salida$)/, "salida"],
        [/^restaurar/, "restaurar"],
        [/^(descargar|exportar)/, "descargar"],
        [/contraseña/, "clave"],
        [/^poner nombre/, "etiqueta"],
        [/peaje/, "peaje"],
        [/^(reporte|ver resumen)/, "reporte"],
        [/^enviar/, "enviar"],
        [/^quitar/, "quitar"],
        [/^ver\b/, "ver"],
    ];
    const actionIconSelector = [
        ".row-menu-panel .button", ".outside-list .button:not(.icon)", ".page-heading .actions .button",
        ".gate-dock .button", ".notification-actions .button", ".notification-detail-actions .button",
    ].join(", ");
    const decorateActionIcons = (root = doc) => {
        const source = doc.getElementById("action-icons");
        if (!source) return;
        root.querySelectorAll?.(actionIconSelector).forEach((control) => {
            if (control.dataset.iconReady || control.querySelector("svg")) return;
            control.dataset.iconReady = "1";
            const text = control.textContent.trim().toLowerCase();
            const rule = actionIconRules.find(([pattern]) => pattern.test(text));
            const icon = rule && source.content.querySelector(`[data-icon="${rule[1]}"] svg`);
            if (!icon) return;
            const clone = icon.cloneNode(true);
            clone.classList.add("action-icon");
            control.classList.add("has-action-icon");
            control.prepend(clone);
        });
    };

    const enhance = (root = doc) => {
        updateElapsedTimes(root);
        decorateActionIcons(root);
        initializeChips(root);
        window.FuturoControls?.initialize(root);
        initializeFlashMessages(root);
        initializeStatusForms(root);
        initializePostForms(root);
        initializeMenus(root);
        initializeSortableTables(root);
        initializeAutomaticFilterForms(root);
        initializeTableAccessibility(root);
        initializeCharCounters(root);
        initializeTabs(root);
        root.querySelectorAll?.("[data-check-picker]").forEach(refreshPicker);
    };

    let activeFilterRequest = null;
    let activeFilterUrl = "";
    let busyTimer = null;
    const setUpdating = (busy) => {
        window.clearTimeout(busyTimer);
        const indicator = doc.querySelector(".update-indicator");
        if (!indicator) return;
        if (!busy) indicator.hidden = true;
        else busyTimer = window.setTimeout(() => { indicator.hidden = false; }, 180);
    };
    const loadFilteredContent = async (url, { pushHistory = true, reportError = true } = {}) => {
        const currentMain = doc.querySelector("main.page");
        if (!currentMain) return false;
        // Un mismo pedido en curso no se repite (p. ej. un onchange en la plantilla más el filtro automático).
        if (activeFilterRequest && activeFilterUrl === url.href) return false;
        activeFilterRequest?.abort();
        const controller = new AbortController();
        activeFilterRequest = controller;
        activeFilterUrl = url.href;
        const scrollPosition = { x: window.scrollX, y: window.scrollY };
        const tablePositions = Array.from(currentMain.querySelectorAll(".table-wrap"), (table) => table.scrollLeft);
        const activeElement = doc.activeElement;
        const activeFilter = activeElement?.name && isLiveFilterForm(activeElement.form)
            ? { name: activeElement.name, value: activeElement.value, start: activeElement.selectionStart, end: activeElement.selectionEnd }
            : null;
        currentMain.classList.add("is-live-updating");
        currentMain.setAttribute("aria-busy", "true");
        setUpdating(true);
        try {
            const response = await fetch(url.href, { credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" }, signal: controller.signal });
            if (!response.ok) throw new Error(`Respuesta ${response.status}`);
            if (!(response.headers.get("content-type") || "").includes("text/html")) throw new Error("La respuesta no contiene la pantalla.");
            const nextDocument = new DOMParser().parseFromString(await response.text(), "text/html");
            if (controller.signal.aborted || activeFilterRequest !== controller) return false;
            const nextMain = nextDocument.querySelector("main.page");
            if (!nextMain) {
                if (nextDocument.querySelector(".login-shell")) {
                    window.location.assign(new URL("/ingresar/", window.location.href).href);
                    return false;
                }
                throw new Error("No se encontró el contenido actualizado.");
            }
            closeFloatingMenus();
            // Una lista más corta necesita conservar espacio para no recortar la posición vertical.
            if (scrollPosition.y > 0) currentMain.style.minHeight = `${scrollPosition.y + window.innerHeight - currentMain.offsetTop}px`;
            currentMain.innerHTML = nextMain.innerHTML;
            syncFlashMessages(nextDocument);
            doc.title = nextDocument.title || doc.title;
            if (pushHistory && window.location.href !== url.href) window.history.pushState({ liveFilter: true }, "", url.href);
            enhance(currentMain);
            updateNavigation();
            currentMain.querySelectorAll(".table-wrap").forEach((table, index) => { table.scrollLeft = tablePositions[index] || 0; });
            if (activeFilter) {
                const nextInput = Array.from(currentMain.querySelectorAll("input, select")).find((input) => input.name === activeFilter.name && input.value === activeFilter.value);
                nextInput?.focus({ preventScroll: true });
                if (nextInput && typeof activeFilter.start === "number") nextInput.setSelectionRange?.(activeFilter.start, activeFilter.end);
            }
            window.scrollTo(scrollPosition.x, scrollPosition.y);
            window.requestAnimationFrame(() => {
                window.scrollTo(scrollPosition.x, scrollPosition.y);
                currentMain.style.removeProperty("min-height");
            });
            doc.dispatchEvent(new CustomEvent("app:content-updated"));
            return true;
        } catch (failure) {
            if (failure.name !== "AbortError" && reportError) {
                showFeedback("No se pudo actualizar la lista. Volvé a seleccionar el filtro para reintentar.", { tone: "error" });
            }
            return false;
        } finally {
            if (activeFilterRequest === controller) {
                activeFilterRequest = null;
                activeFilterUrl = "";
                currentMain.classList.remove("is-live-updating");
                currentMain.removeAttribute("aria-busy");
                setUpdating(false);
            }
        }
    };

    doc.addEventListener("submit", (event) => {
        const form = event.target;
        if (!isLiveFilterForm(form) || event.defaultPrevented) return;
        event.preventDefault();
        const url = new URL(form.action || window.location.href, window.location.href);
        const params = new URLSearchParams(new FormData(form));
        if (event.submitter?.name) params.set(event.submitter.name, event.submitter.value);
        url.search = params.toString();
        loadFilteredContent(url);
    });

    // Marcar peaje y otros POST que actualizan la lista en el lugar.
    doc.addEventListener("submit", async (event) => {
        const form = event.target.closest?.("form[data-instant-post]");
        if (!form || event.defaultPrevented) return;
        event.preventDefault();
        const currentMain = doc.querySelector("main.page");
        if (!currentMain) return;
        const scrollPosition = { x: window.scrollX, y: window.scrollY };
        currentMain.classList.add("is-live-updating");
        currentMain.setAttribute("aria-busy", "true");
        try {
            const response = await fetch(form.action, {
                method: "POST", body: new FormData(form), credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            const contentType = response.headers.get("content-type") || "";
            if (contentType.includes("application/json")) {
                const result = await response.json();
                if (!response.ok || !result.ok) throw new Error(result.error || statusMessage(response.status));
                const refreshed = await loadFilteredContent(new URL(window.location.href), { pushHistory: false, reportError: false });
                if (!refreshed && form.isConnected) {
                    resetPostFormState(form);
                    showFeedback("Peaje guardado. La lista no pudo actualizarse; volvé a seleccionar un filtro para verla.", { tone: "warning" });
                }
                return;
            }
            if (!response.ok) throw new Error(statusMessage(response.status));
            if (!contentType.includes("text/html")) throw new Error("La respuesta no es una pantalla de la aplicación.");
            const nextDocument = new DOMParser().parseFromString(await response.text(), "text/html");
            const nextMain = nextDocument.querySelector("main.page");
            if (!nextMain) throw new Error("No se encontró el contenido actualizado.");
            closeFloatingMenus();
            currentMain.innerHTML = nextMain.innerHTML;
            syncFlashMessages(nextDocument);
            doc.title = nextDocument.title || doc.title;
            enhance(currentMain);
            window.requestAnimationFrame(() => window.scrollTo(scrollPosition.x, scrollPosition.y));
        } catch (failure) {
            if (form.isConnected) resetPostFormState(form);
            showFeedback(failure?.message && !/^Respuesta|fetch/i.test(failure.message) ? failure.message : "No se pudo guardar. Intentá nuevamente.", { tone: "error" });
        } finally {
            currentMain.classList.remove("is-live-updating");
            currentMain.removeAttribute("aria-busy");
        }
    });

    doc.addEventListener("click", (event) => {
        const link = event.target.closest?.(".filters a[href], .pagination a[href]");
        if (!link || link.target || link.hasAttribute("download") || link.hasAttribute("data-sync-query") || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
        const url = new URL(link.href, window.location.href);
        if (url.origin !== window.location.origin || url.pathname.includes("exportar")) return;
        event.preventDefault();
        loadFilteredContent(url);
    });

    const filterTypingTimers = new WeakMap();
    const requestAutomaticFilter = (form, delay = 0) => {
        if (!isLiveFilterForm(form)) return;
        window.clearTimeout(filterTypingTimers.get(form));
        filterTypingTimers.set(form, window.setTimeout(() => {
            filterTypingTimers.delete(form);
            if (form.isConnected) form.requestSubmit();
        }, delay));
    };
    doc.addEventListener("change", (event) => {
        const control = event.target;
        if (!(control instanceof Element) || pickerRoot(control)) return;
        if (control.form) syncQueryLinks(control.form);
        if (control.matches("[data-export-format]")) return;
        if (!control.matches("select, input[type='date'], input[type='month'], input[type='number'], input[type='checkbox'], input[type='radio']")) return;
        requestAutomaticFilter(control.form);
    });
    doc.addEventListener("input", (event) => {
        const control = event.target;
        if (event.isComposing || !(control instanceof Element) || pickerRoot(control) || !control.matches('input[type="search"], input[type="text"], input:not([type])')) return;
        requestAutomaticFilter(control.form, 350);
    });

    /* Asistencia: detalle desplegable por persona y avisos con toque. */
    doc.addEventListener("click", (event) => {
        const employeeToggle = event.target.closest?.("[data-attendance-employee-toggle]");
        if (employeeToggle) {
            const employee = employeeToggle.closest("[data-attendance-employee]");
            const open = !employee.classList.contains("is-open");
            doc.querySelectorAll("[data-attendance-employee]").forEach((item) => {
                const isOpen = item === employee && open;
                item.classList.toggle("is-open", isOpen);
                item.querySelector("[data-attendance-employee-toggle]")?.setAttribute("aria-expanded", String(isOpen));
                const detail = item.querySelector("[data-attendance-employee-detail]");
                if (detail) {
                    detail.setAttribute("aria-hidden", String(!isOpen));
                    detail.inert = !isOpen;
                }
            });
        }
        event.target.closest?.("[data-attendance-tooltip]")?.classList.toggle("is-tooltip-open");
    });

    window.addEventListener("popstate", () => loadFilteredContent(new URL(window.location.href), { pushHistory: false }));

    window.FuturoApp = { showFeedback, confirm: openConfirm, announce, enhance };
    enhance(doc);
    syncNavMode();
    updateNavigation();
})();
