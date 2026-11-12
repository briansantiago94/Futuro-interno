(() => {
    let sequence = 0;
    const canonical = value => value.normalize('NFKD').replace(/\p{M}/gu, '').toLocaleLowerCase().replace(/[.,\-_]+/g, ' ').replace(/\s+/g, ' ').trim();
    const matchesQuery = (label, query) => canonical(query).split(' ').every(term => canonical(label).split(' ').some(word => word.startsWith(term)));
    const element = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };
    const button = (text, className = "button") => {
        const node = element("button", className, text);
        node.type = "button";
        return node;
    };
    const pad = (value) => String(value).padStart(2, "0");
    const localDate = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

    // Hora de la aplicación: zona del servidor y, si el reloj del equipo está corrido, la hora del servidor (UI-31).
    const time = (() => {
        const zone = document.body?.dataset.timeZone || "";
        const serverTime = Number(document.body?.dataset.serverTime) * 1000;
        const navigation = performance.getEntriesByType?.("navigation")?.[0];
        const fresh = !navigation || (navigation.type !== "back_forward" && navigation.transferSize !== 0);
        const drift = serverTime && fresh ? serverTime - Date.now() : 0;
        const useDrift = Math.abs(drift) > 90000;
        const now = () => new Date(Date.now() + (useDrift ? drift : 0));
        let formatter = null;
        try {
            formatter = new Intl.DateTimeFormat("en-CA", { timeZone: zone || undefined, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
        } catch { formatter = null; }
        const parts = (date = now()) => {
            if (!formatter) return { date: localDate(date), hour: date.getHours(), minute: date.getMinutes() };
            const map = Object.fromEntries(formatter.formatToParts(date).map((part) => [part.type, part.value]));
            return { date: `${map.year}-${map.month}-${map.day}`, hour: Number(map.hour) % 24, minute: Number(map.minute) };
        };
        const warning = () => {
            const reasons = [];
            if (useDrift) reasons.push(`La hora de este equipo difiere ${Math.round(Math.abs(drift) / 60000)} min de la del servidor.`);
            const sample = new Date();
            const zoned = parts(sample);
            if (formatter && (zoned.hour !== sample.getHours() || zoned.minute !== sample.getMinutes())) reasons.push(`La zona horaria del equipo no es la de la aplicación (${zone}).`);
            return reasons.length ? `${reasons.join(" ")} El reloj y el botón «Ahora» usan la hora de la aplicación.` : "";
        };
        return { zone, now, parts, warning };
    })();
    const changed = (input) => {
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
    };
    const modal = (title, opener) => {
        const dialog = element("dialog", "app-dialog");
        const heading = element("h2", "", title);
        heading.id = `dialog-title-${++sequence}`;
        dialog.setAttribute("aria-labelledby", heading.id);
        dialog.append(heading);
        const closeButton = button('×', 'dialog-close');
        closeButton.setAttribute('aria-label', 'Cerrar diálogo');
        closeButton.addEventListener('click', () => dialog.close());
        heading.classList.add('dialog-heading');
        heading.append(closeButton);
        document.body.append(dialog);
        dialog.addEventListener("close", () => { dialog.remove(); if (opener?.isConnected) opener.focus(); });
        dialog.addEventListener("click", (event) => { if (event.target === dialog) {
            const box = dialog.getBoundingClientRect();
            if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dialog.close();
        } });
        return dialog;
    };

    const setupCombo = (source) => {
        if (source.dataset.comboReady) return;
        source.dataset.comboReady = "true";
        const isSelect = source.tagName === "SELECT";
        const fieldLabel = source.closest("label")?.querySelector("span")?.textContent;
        const rawOptions = isSelect
            ? Array.from(source.options).filter(option => option.value).map(option => ({ value: option.value, label: option.textContent.trim() }))
            : JSON.parse(source.dataset.suggestions || "[]").map(value => ({ value, label: value }));
        const deduplicated = new Map();
        const punctuation = label => (label.match(/[.,\-_]/g) || []).length;
        rawOptions.forEach(option => {
            const key = canonical(option.label);
            const previous = deduplicated.get(key);
            if (!previous || punctuation(option.label) < punctuation(previous.label)) deduplicated.set(key, option);
        });
        const options = isSelect ? rawOptions : [...deduplicated.values()];
        const wrapper = element("span", "app-combo");
        source.before(wrapper);
        const input = isSelect ? element("input") : source;
        if (isSelect) {
            source.hidden = true;
            input.type = "text";
            input.required = source.required;
            source.required = false;
            input.disabled = source.disabled;
            input.id = `${source.id}-search`;
            source.labels?.forEach(label => { label.htmlFor = input.id; });
            input.value = options.find(option => option.value === source.value)?.label || "";
            input.placeholder = "Escribir o seleccionar…";
            wrapper.append(source);
        }
        input.autocomplete = "off";
        if (fieldLabel) input.setAttribute("aria-label", fieldLabel);
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-expanded", "false");
        const list = element("span", "app-combo-list");
        list.id = `combo-list-${++sequence}`;
        list.setAttribute("role", "listbox");
        list.hidden = true;
        input.setAttribute("aria-controls", list.id);
        const toggle = button("", "combo-toggle");
        toggle.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6"/></svg>';
        toggle.setAttribute("aria-label", "Mostrar opciones");
        wrapper.append(input, toggle, list);
        let active = -1;
        let matches = [];
        const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); active = -1; };
        const setActive = (index) => {
            const rows = Array.from(list.querySelectorAll(".combo-option"));
            if (!rows.length) {
                active = -1;
                input.removeAttribute("aria-activedescendant");
                return;
            }
            active = (index + rows.length) % rows.length;
            rows.forEach((row, rowIndex) => row.setAttribute("aria-selected", String(rowIndex === active)));
            input.setAttribute("aria-activedescendant", rows[active].id);
            rows[active].scrollIntoView({ block: "nearest" });
        };
        const select = (option) => {
            input.value = option.label;
            if (isSelect) { source.value = option.value; input.setCustomValidity(""); changed(source); }
            else changed(input);
            close();
            input.focus();
        };
        const open = (all = false) => {
            matches = options.filter(option => all || matchesQuery(option.label, input.value));
            list.replaceChildren();
            active = -1;
            input.removeAttribute("aria-activedescendant");
            for (const [index, option] of matches.entries()) {
                const row = element("span", "combo-option", option.label);
                row.id = `${list.id}-${index}`;
                row.setAttribute("role", "option");
                row.setAttribute("aria-selected", "false");
                row.addEventListener("mousedown", event => event.preventDefault());
                row.addEventListener("click", () => select(option));
                list.append(row);
            }
            if (!matches.length) list.append(element("span", "combo-empty", isSelect ? "No hay coincidencias en la lista." : "Se usará el nombre escrito."));
            list.hidden = false;
            input.setAttribute("aria-expanded", "true");
            if (matches.length) setActive(0);
        };
        input.addEventListener("focus", () => open(isSelect));
        input.addEventListener("input", (event) => {
            if (event.isComposing) { close(); return; }
            if (isSelect) {
                const match = options.find(option => canonical(option.label) === canonical(input.value));
                source.value = match?.value || "";
                input.setCustomValidity(input.value && !match ? "Seleccioná un vehículo de la lista." : "");
                changed(source);
            }
            open(false, isSelect);
        });
        input.addEventListener("keydown", event => {
            if (event.isComposing) return;
            if (event.key === "Escape" && !list.hidden) { close(); event.preventDefault(); }
            if (["ArrowDown", "ArrowUp"].includes(event.key)) {
                event.preventDefault();
                if (list.hidden) open(!input.value.trim());
                if (!matches.length) return;
                setActive(active < 0 ? (event.key === "ArrowDown" ? 0 : matches.length - 1) : active + (event.key === "ArrowDown" ? 1 : -1));
            }
            if (isSelect && event.key === "Home" && !list.hidden && matches.length) { event.preventDefault(); setActive(0); }
            if (isSelect && event.key === "End" && !list.hidden && matches.length) { event.preventDefault(); setActive(matches.length - 1); }
            if (["Enter", "Tab"].includes(event.key) && !list.hidden && matches.length && (isSelect || active >= 0)) {
                if (event.key === "Tab") {
                    if (active >= 0 && !event.shiftKey) select(matches[active]);
                    else close();
                    return; // El navegador avanza naturalmente al siguiente campo.
                }
                event.preventDefault();
                event.stopPropagation();
                select(matches[active >= 0 ? active : 0]);
            }
        });
        toggle.addEventListener("click", () => { if (list.hidden) { input.focus(); open(!input.value.trim()); } else close(); });
        wrapper.addEventListener("focusout", () => setTimeout(() => { if (!wrapper.contains(document.activeElement)) close(); }, 0));
    };

    const setupTime = (input) => {
        if (input.dataset.timeReady) return;
        input.dataset.timeReady = "true";
        const hasDate = input.type === "datetime-local";
        const required = input.required;
        const wrapper = element("span", "app-time-control");
        input.before(wrapper);
        const trigger = button("", "time-trigger");
        trigger.id = `${input.id || `time-${++sequence}`}-picker`;
        const label = input.closest("label")?.querySelector("span")?.textContent || "Hora";
        trigger.setAttribute("aria-label", label);
        trigger.setAttribute("aria-haspopup", "dialog");
        trigger.disabled = input.disabled;
        input.type = "hidden";
        wrapper.append(input, trigger);
        const refresh = () => {
            const [date, time] = hasDate ? input.value.split("T") : ["", input.value];
            trigger.textContent = input.value ? `◷  ${hasDate ? date.split("-").reverse().join("/") + " · " : ""}${(time || "").slice(0, 5)}` : "◷  Seleccionar hora";
        };
        input.addEventListener("change", refresh);
        refresh();
        trigger.addEventListener("click", () => {
            const now = time.parts();
            const parts = hasDate ? input.value.split("T") : ["", input.value];
            let [hour, minute] = (parts[1] || `${pad(now.hour)}:${pad(now.minute)}`).split(":").map(Number);
            const dialog = modal(label, trigger);
            let date;
            if (hasDate) {
                const dateLabel = element("label", "field");
                dateLabel.append(element("span", "", "Fecha"));
                date = element("input"); date.type = "date"; date.required = true; date.value = parts[0] || now.date;
                dateLabel.append(date); dialog.append(dateLabel);
            }
            const preview = element("div", "time-preview");
            preview.setAttribute("aria-live", "polite");
            dialog.append(preview);
            const columns = element("div", "time-columns");
            const repaint = () => {
                preview.textContent = `${pad(hour)}:${pad(minute)}`;
                columns.querySelectorAll("[data-time-value]").forEach(item => item.setAttribute("aria-pressed", String(Number(item.dataset.timeValue) === (item.dataset.unit === "hour" ? hour : minute))));
            };
            for (const [unit, count, title] of [["hour", 24, "Hora"], ["minute", 60, "Minutos"]]) {
                const column = element("div"); column.append(element("strong", "time-unit-label", title));
                const grid = element("div", "time-grid");
                grid.setAttribute("role", "group"); grid.setAttribute("aria-label", title);
                for (let value = 0; value < count; value++) {
                    const option = button(pad(value), "time-option");
                    option.dataset.unit = unit; option.dataset.timeValue = value;
                    option.addEventListener("click", () => { if (unit === "hour") hour = value; else minute = value; repaint(); });
                    grid.append(option);
                }
                column.append(grid); columns.append(column);
            }
            dialog.append(columns);
            const actions = element("div", "dialog-actions");
            const current = button("Ahora");
            current.addEventListener("click", () => { const currentTime = time.parts(); hour = currentTime.hour; minute = currentTime.minute; if (date) { date.value = currentTime.date; date.dispatchEvent(new Event("change", { bubbles: true })); } repaint(); });
            actions.append(current);
            if (!required) {
                const clear = button("Sin hora");
                clear.addEventListener("click", () => { input.value = ""; changed(input); dialog.close(); }); actions.append(clear);
            }
            const cancel = button("Cancelar"); cancel.addEventListener("click", () => dialog.close());
            const apply = button("Aplicar", "button primary");
            apply.addEventListener("click", () => { if (date && !date.reportValidity()) return; input.value = `${date ? date.value + "T" : ""}${pad(hour)}:${pad(minute)}`; changed(input); dialog.close(); });
            actions.append(cancel, apply); dialog.append(actions); repaint(); dialog.showModal();
            columns.querySelectorAll('[aria-pressed="true"]').forEach(item => item.scrollIntoView({ block: "nearest" }));
        });
    };

    // Interceptar antes del bloqueo de doble envío y del POST instantáneo existente.
    document.addEventListener("submit", event => {
        const form = event.target;
        if (!form.matches("form[data-toll-prompt]")) return;
        if (form.dataset.loadConfirmed) { delete form.dataset.loadConfirmed; return; }
        event.preventDefault(); event.stopImmediatePropagation();
        const submitter = event.submitter;
        const dialog = modal("Marcar peaje", submitter);
        dialog.append(element("p", "muted", "Escribí la carga de este movimiento."));
        const label = element("label", "field"); label.append(element("span", "", "Carga"));
        const input = element("textarea"); input.rows = 3; input.maxLength = 240; input.placeholder = "Ej.: 2 palets de cemento, arena…";
        input.value = form.querySelector('[name="toll_load"]')?.value || "";
        label.append(input); dialog.append(label);
        const actions = element("div", "dialog-actions");
        const cancel = button("Cancelar"); cancel.addEventListener("click", () => dialog.close());
        const save = button("Guardar peaje", "button primary");
        save.addEventListener("click", () => {
            let value = form.querySelector('[name="toll_load"]');
            if (!value) { value = element("input"); value.type = "hidden"; value.name = "toll_load"; form.append(value); }
            value.value = input.value.trim(); form.dataset.loadConfirmed = "true";
            dialog.close(); form.requestSubmit(submitter);
        });
        actions.append(cancel, save); dialog.append(actions); window.FuturoApp?.enhance(dialog); dialog.showModal(); input.focus();
    }, true);

    const initialize = (root = document) => {
        root.querySelectorAll("[data-step-km]").forEach((control) => {
            if (control.dataset.stepIconReady) return;
            control.dataset.stepIconReady = "1";
            control.innerHTML = Number(control.dataset.stepKm) > 0
                ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M5 12h14"/><path d="M12 5v14"/></svg>'
                : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M5 12h14"/></svg>';
        });
        root.querySelectorAll("input[data-suggestions], select[data-search-select]").forEach(setupCombo);
        root.querySelectorAll('input[type="time"], input[type="datetime-local"]').forEach(setupTime);
    };
    window.FuturoControls = { initialize, time };
    initialize();
})();
