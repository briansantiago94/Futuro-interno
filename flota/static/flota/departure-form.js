// Extraído de la plantilla para cumplir la CSP (script-src 'self').
(() => {
    const vehicleKmData = JSON.parse(document.getElementById("vehicle-km-data").textContent);
    const tollRules = JSON.parse(document.getElementById("toll-rules-data").textContent);
    const form = document.querySelector(".form-panel form");
    const vehicleSelect = document.getElementById("id_vehicle");
    const worksiteSelect = document.getElementById("id_worksite_choice");
    const destinationInput = document.getElementById("id_destination_custom");
    const tollLoadInput = document.getElementById("id_toll_load");
    const tollNotice = document.getElementById("toll-rule-notice");
    const tollDialog = document.getElementById("toll-load-dialog");
    const tollDialogVehicle = document.getElementById("toll-dialog-vehicle");
    const tollDialogWorksite = document.getElementById("toll-dialog-worksite");
    const tollDialogInput = document.getElementById("toll-load-dialog-input");
    const tollDialogError = document.getElementById("toll-load-dialog-error");
    const tollDialogAccept = document.getElementById("toll-load-accept");
    const tollDialogBack = document.getElementById("toll-load-back");
    const departureKmInput = document.getElementById("id_departure_km");
    const departureKmField = document.getElementById("departure-km-field");
    const departureKmMode = document.getElementById("departure-km-mode");
    const departureKmHelp = departureKmMode ? departureKmMode.textContent : "";
    let departureKmEdited = false;
    let activeTollKey = "";
    let dismissedTollKey = "";

    function fillDepartureKm(forceFill) {
        const data = vehicleKmData[vehicleSelect.value];
        if (!data) {
            departureKmInput.disabled = false;
            departureKmField.classList.remove("muted-field");
            departureKmMode.textContent = departureKmHelp;
            return;
        }
        if (!data.tracks_mileage || data.uses_estimated_distance) {
            departureKmInput.value = "";
            departureKmInput.disabled = true;
            departureKmField.classList.add("muted-field");
            departureKmMode.textContent = data.uses_estimated_distance
                ? "Este vehículo carga los KM recorridos al registrar la entrada."
                : "Este vehículo no controla KM.";
            return;
        }
        departureKmInput.disabled = false;
        departureKmField.classList.remove("muted-field");
        departureKmMode.textContent = "Se completa con el último KM registrado. Corregilo si no coincide con el tablero.";
        if ((forceFill || !departureKmInput.value) && data.current_km !== null) {
            departureKmInput.value = data.current_km;
        }
    }

    // Misma comparación que el servidor: sin espacios sobrantes ni mayúsculas.
    const worksiteKey = (value) => (value || "").trim().split(/\s+/).join(" ").toLocaleLowerCase();

    function selectedDestination() {
        const custom = destinationInput?.value.trim();
        if (custom) return custom;
        const selected = worksiteSelect?.selectedOptions?.[0];
        return selected && selected.value ? selected.textContent.trim() : "";
    }

    function currentTollMatch() {
        const raw = selectedDestination();
        let destinations;
        try { destinations = raw.startsWith("[") ? JSON.parse(raw) : raw.split(/\r?\n/); }
        catch { destinations = []; }
        const keys = Array.isArray(destinations) ? destinations.map(worksiteKey) : [];
        const worksite = (tollRules[vehicleSelect.value] || []).find(name => keys.includes(worksiteKey(name)));
        if (!worksite) return null;
        const vehicleLabel = vehicleSelect.selectedOptions[0]?.textContent.trim() || "este vehículo";
        return { key: `${vehicleSelect.value}:toll`, vehicleLabel, worksite };
    }

    function clearTemporaryTollLoad() {
        if (tollLoadInput) tollLoadInput.value = "";
        if (tollDialogInput) tollDialogInput.value = "";
    }

    function updateTollNotice({ openPrompt = false } = {}) {
        const match = currentTollMatch();
        if (!match) {
            tollNotice.hidden = true;
            activeTollKey = "";
            dismissedTollKey = "";
            clearTemporaryTollLoad();
            return null;
        }
        if (activeTollKey && activeTollKey !== match.key) clearTemporaryTollLoad();
        activeTollKey = match.key;
        tollNotice.hidden = false;
        tollNotice.textContent = `Esta salida se va a marcar como peaje: en la obra ${match.worksite}, ${match.vehicleLabel} paga peaje.`;
        if (openPrompt && tollDialog && !tollLoadInput.value && dismissedTollKey !== match.key) openTollDialog();
        return match;
    }

    function openTollDialog() {
        const match = updateTollNotice();
        if (!match || !tollDialog) return;
        tollDialogVehicle.textContent = match.vehicleLabel;
        tollDialogWorksite.textContent = match.worksite;
        tollDialogInput.value = tollLoadInput.value;
        tollDialogError.hidden = true;
        tollDialog.showModal();
        tollDialogInput.focus();
    }

    function acceptTollLoad() {
        const value = tollDialogInput.value.trim();
        if (!value) {
            tollDialogError.hidden = false;
            tollDialogInput.focus();
            return;
        }
        tollLoadInput.value = value;
        dismissedTollKey = "";
        tollDialog.close("accepted");
    }

    if (vehicleSelect && destinationInput && tollNotice) {
        vehicleSelect.addEventListener("change", () => updateTollNotice({ openPrompt: true }));
        worksiteSelect?.addEventListener("change", () => updateTollNotice({ openPrompt: true }));
        destinationInput.addEventListener("input", () => updateTollNotice({ openPrompt: true }));
        destinationInput.addEventListener("change", () => updateTollNotice({ openPrompt: true }));
        updateTollNotice({ openPrompt: Boolean(tollLoadInput?.closest("form")?.querySelector("[data-page-error]")) });
    }

    tollDialogAccept?.addEventListener("click", acceptTollLoad);
    tollDialogInput?.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            acceptTollLoad();
        }
    });
    tollDialogBack?.addEventListener("click", () => {
        dismissedTollKey = activeTollKey;
        tollDialog.close("back");
    });
    form?.addEventListener("submit", (event) => {
        if (!departureKmEdited) fillDepartureKm(false);
        const match = updateTollNotice();
        if (!match || tollLoadInput.value.trim()) return;
        event.preventDefault();
        openTollDialog();
    });

    if (vehicleSelect && departureKmInput && departureKmField && departureKmMode) {
        vehicleSelect.addEventListener("change", () => {
            departureKmEdited = false;
            fillDepartureKm(true);
        });
        departureKmInput.addEventListener("input", () => { departureKmEdited = true; });
        const syncInitialKm = () => {
            if (!departureKmEdited) fillDepartureKm(false);
        };
        window.addEventListener("load", syncInitialKm);
        window.addEventListener("pageshow", syncInitialKm);
        fillDepartureKm(false);
        document.querySelectorAll("[data-step-km]").forEach((button) => {
            button.addEventListener("click", () => {
                if (departureKmInput.disabled) return;
                const current = Number(departureKmInput.value || 0);
                departureKmInput.value = Math.max(0, current + Number(button.dataset.stepKm));
            });
        });
    }
})();
