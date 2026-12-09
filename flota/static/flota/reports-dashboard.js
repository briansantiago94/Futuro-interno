// Extraído de la plantilla para cumplir la CSP (script-src 'self').
(() => {
    const settings = document.currentScript.dataset;
    const currentYear = Number(settings.currentYear);
    const currentMonth = settings.currentMonth;
    document.querySelectorAll(".export-period-form, form[action*='asistencia/exportar']").forEach((form) => {
        const select = form.querySelector(".export-period, select[name='period']");
        const date = form.querySelector(".report-date");
        const month = form.querySelector(".report-month");
        const week = form.querySelector(".report-week");
        const year = form.querySelector(".report-year");
        const monthInput = form.querySelector("select[name='month']");
        const weekInput = form.querySelector("select[name='week']");
        const yearInput = form.querySelector("[name='year']");
        const setVisible = (group, visible) => {
            if (!group) return;
            group.hidden = !visible;
            group.querySelectorAll("input, select").forEach((input) => { input.disabled = !visible; });
        };
        const syncWeeks = () => {
            if (!weekInput || !monthInput) return;
            const previous = weekInput.value;
            const days = new Date(Number(yearInput?.value || currentYear), Number(monthInput.value), 0).getDate();
            const total = Math.ceil(days / 7);
            weekInput.innerHTML = Array.from({ length: total }, (_, index) => `<option value="${index + 1}">${index + 1}</option>`).join("");
            if (previous && Number(previous) <= total) weekInput.value = previous;
        };
        const refresh = () => {
            const weekly = select.value === "weekly";
            const monthly = select.value === "monthly";
            if (weekly && monthInput && !monthInput.value) monthInput.value = currentMonth;
            setVisible(date, !monthly && !weekly);
            setVisible(month, monthly || weekly);
            setVisible(week, weekly);
            setVisible(year, monthly || weekly);
            syncWeeks();
        };
        select.addEventListener("change", refresh);
        monthInput?.addEventListener("change", syncWeeks);
        yearInput?.addEventListener("change", syncWeeks);
        refresh();
    });

    const periodSelect = document.getElementById("vehicle-report-period");
    const monthSelect = document.getElementById("vehicle-report-month");
    if (periodSelect && monthSelect) {
        const updateMonthVisibility = () => { monthSelect.closest("label").hidden = periodSelect.value === "yearly"; };
        periodSelect.addEventListener("change", updateMonthVisibility);
        updateMonthVisibility();
    }

    document.querySelectorAll("[data-attendance-person-picker]").forEach((picker) => {
        const select = picker.querySelector("[data-person-select]");
        const selection = picker.querySelector("[data-person-selection]");
        const emptyMessage = picker.querySelector("[data-person-empty]");
        if (!select || !selection) return;
        const syncEmptyMessage = () => {
            if (emptyMessage) emptyMessage.hidden = Boolean(selection.querySelector(".chip"));
        };
        const addPerson = (option) => {
            const personId = option?.value;
            if (!personId || selection.querySelector(`[data-person-id="${personId}"]`)) return;
            const name = option.textContent.trim();
            const chip = document.createElement("span");
            chip.className = "chip";
            chip.dataset.personId = personId;
            const remove = document.createElement("button");
            remove.type = "button";
            remove.className = "chip-remove";
            remove.textContent = "×";
            remove.setAttribute("aria-label", `Quitar ${name}`);
            const label = document.createElement("span");
            label.textContent = name;
            const input = document.createElement("input");
            input.type = "hidden";
            input.name = "staff";
            input.setAttribute("value", personId);
            remove.addEventListener("click", () => {
                option.disabled = false;
                chip.remove();
                syncEmptyMessage();
                select.focus();
            });
            chip.append(label, remove, input);
            selection.append(chip);
            option.disabled = true;
            select.value = "";
            syncEmptyMessage();
        };
        select.addEventListener("change", () => addPerson(select.selectedOptions[0]));
        syncEmptyMessage();
    });
})();
