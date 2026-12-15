/* Editor de foto de perfil: al elegir una imagen se abre un recuadro para moverla,
   hacer zoom y girarla. Lo que queda dentro del círculo se guarda como un JPEG
   cuadrado y liviano en el mismo campo del formulario. */
(() => {
    "use strict";
    const doc = document;
    const OUTPUT = 640;
    const MAX_ZOOM = 5;

    const make = (tag, className, text) => {
        const node = doc.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    };

    const loadImage = (file) => new Promise((resolve, reject) => {
        const url = URL.createObjectURL(file);
        const image = new Image();
        image.decoding = "async";
        image.onload = () => resolve({ image, url });
        image.onerror = () => { URL.revokeObjectURL(url); reject(new Error("imagen")); };
        image.src = url;
    });

    const openEditor = ({ image, url }, fileName) => new Promise((resolve) => {
        const dialog = make("dialog", "app-dialog photo-crop-dialog");
        dialog.setAttribute("aria-labelledby", "photo-crop-title");
        const heading = make("h2", "dialog-heading", "Ajustar foto");
        heading.id = "photo-crop-title";
        const help = make("p", "photo-crop-help", "Arrastrá para mover y usá el zoom para acercar. Se guarda lo que queda dentro del círculo.");
        const stage = make("div", "photo-crop-stage");
        stage.tabIndex = 0;
        stage.setAttribute("role", "application");
        stage.setAttribute("aria-label", "Foto: arrastrá o usá las flechas para mover, + y - para zoom");
        const picture = image.cloneNode();
        picture.className = "photo-crop-image";
        picture.alt = "";
        picture.draggable = false;
        const mask = make("div", "photo-crop-mask");
        stage.append(picture, mask);

        const tools = make("div", "photo-crop-tools");
        const zoomOut = make("button", "button small photo-crop-step", "−");
        zoomOut.type = "button";
        zoomOut.setAttribute("aria-label", "Alejar");
        const slider = make("input", "photo-crop-zoom");
        Object.assign(slider, { type: "range", min: "1", max: String(MAX_ZOOM), step: "0.01", value: "1" });
        slider.setAttribute("aria-label", "Zoom");
        const zoomIn = make("button", "button small photo-crop-step", "+");
        zoomIn.type = "button";
        zoomIn.setAttribute("aria-label", "Acercar");
        const rotate = make("button", "button small photo-crop-rotate", "Girar");
        rotate.type = "button";
        tools.append(zoomOut, slider, zoomIn, rotate);

        const actions = make("div", "dialog-actions");
        const cancel = make("button", "button", "Cancelar");
        cancel.type = "button";
        const accept = make("button", "button primary", "Usar foto");
        accept.type = "button";
        actions.append(cancel, accept);
        dialog.append(heading, help, stage, tools, actions);
        doc.body.append(dialog);

        // Estado: zoom relativo a "cubrir el círculo", desplazamiento en píxeles de pantalla y giro.
        const state = { zoom: 1, x: 0, y: 0, turn: 0 };
        const size = () => stage.clientWidth;
        const naturalSize = () => (state.turn % 2
            ? { w: image.naturalHeight, h: image.naturalWidth }
            : { w: image.naturalWidth, h: image.naturalHeight });
        const scale = () => {
            const { w, h } = naturalSize();
            return (size() / Math.min(w, h)) * state.zoom;
        };
        const clamp = () => {
            const { w, h } = naturalSize();
            const s = scale();
            const limitX = Math.max(0, (w * s - size()) / 2);
            const limitY = Math.max(0, (h * s - size()) / 2);
            state.x = Math.min(limitX, Math.max(-limitX, state.x));
            state.y = Math.min(limitY, Math.max(-limitY, state.y));
        };
        const render = () => {
            clamp();
            const s = scale();
            picture.style.width = `${image.naturalWidth * s}px`;
            picture.style.height = `${image.naturalHeight * s}px`;
            picture.style.transform = `translate(-50%, -50%) translate(${state.x}px, ${state.y}px) rotate(${state.turn * 90}deg)`;
            slider.value = String(state.zoom);
        };
        const setZoom = (value, focusX = 0, focusY = 0) => {
            const next = Math.min(MAX_ZOOM, Math.max(1, value));
            const ratio = next / state.zoom;
            // El punto bajo el dedo o el cursor queda quieto mientras se acerca.
            state.x = focusX - (focusX - state.x) * ratio;
            state.y = focusY - (focusY - state.y) * ratio;
            state.zoom = next;
            render();
        };

        const pointers = new Map();
        let pinch = null;
        const center = (event) => {
            const box = stage.getBoundingClientRect();
            return { x: event.clientX - box.left - box.width / 2, y: event.clientY - box.top - box.height / 2 };
        };
        stage.addEventListener("pointerdown", (event) => {
            stage.setPointerCapture(event.pointerId);
            pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
            stage.classList.add("is-dragging");
            if (pointers.size === 2) {
                const [a, b] = [...pointers.values()];
                pinch = { distance: Math.hypot(a.x - b.x, a.y - b.y), zoom: state.zoom };
            }
        });
        stage.addEventListener("pointermove", (event) => {
            const previous = pointers.get(event.pointerId);
            if (!previous) return;
            const current = { x: event.clientX, y: event.clientY };
            pointers.set(event.pointerId, current);
            if (pointers.size === 2 && pinch) {
                const [a, b] = [...pointers.values()];
                const middle = center({ clientX: (a.x + b.x) / 2, clientY: (a.y + b.y) / 2 });
                setZoom(pinch.zoom * (Math.hypot(a.x - b.x, a.y - b.y) / pinch.distance), middle.x, middle.y);
                return;
            }
            state.x += current.x - previous.x;
            state.y += current.y - previous.y;
            render();
        });
        const release = (event) => {
            pointers.delete(event.pointerId);
            if (pointers.size < 2) pinch = null;
            if (!pointers.size) stage.classList.remove("is-dragging");
        };
        stage.addEventListener("pointerup", release);
        stage.addEventListener("pointercancel", release);
        stage.addEventListener("wheel", (event) => {
            event.preventDefault();
            const focus = center(event);
            setZoom(state.zoom * Math.exp(-event.deltaY / 400), focus.x, focus.y);
        }, { passive: false });
        stage.addEventListener("keydown", (event) => {
            const step = event.shiftKey ? 30 : 10;
            const moves = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] };
            if (moves[event.key]) {
                state.x += moves[event.key][0];
                state.y += moves[event.key][1];
                render();
            } else if (event.key === "+" || event.key === "=") {
                setZoom(state.zoom * 1.15);
            } else if (event.key === "-") {
                setZoom(state.zoom / 1.15);
            } else {
                return;
            }
            event.preventDefault();
        });
        slider.addEventListener("input", () => setZoom(Number(slider.value)));
        zoomIn.addEventListener("click", () => setZoom(state.zoom * 1.25));
        zoomOut.addEventListener("click", () => setZoom(state.zoom / 1.25));
        rotate.addEventListener("click", () => {
            state.turn = (state.turn + 1) % 4;
            [state.x, state.y] = [-state.y, state.x];
            render();
        });

        const finish = (blob) => {
            URL.revokeObjectURL(url);
            dialog.close();
            dialog.remove();
            resolve(blob);
        };
        cancel.addEventListener("click", () => finish(null));
        dialog.addEventListener("cancel", (event) => { event.preventDefault(); finish(null); });
        accept.addEventListener("click", () => {
            const canvas = make("canvas");
            canvas.width = OUTPUT;
            canvas.height = OUTPUT;
            const context = canvas.getContext("2d");
            const ratio = OUTPUT / size();
            const s = scale() * ratio;
            context.fillStyle = "#ffffff";
            context.fillRect(0, 0, OUTPUT, OUTPUT);
            context.imageSmoothingQuality = "high";
            context.translate(OUTPUT / 2 + state.x * ratio, OUTPUT / 2 + state.y * ratio);
            context.rotate((state.turn * Math.PI) / 2);
            context.drawImage(image, (-image.naturalWidth * s) / 2, (-image.naturalHeight * s) / 2, image.naturalWidth * s, image.naturalHeight * s);
            accept.disabled = true;
            canvas.toBlob((blob) => finish(blob ? new File([blob], `${(fileName || "foto").replace(/\.[^.]+$/, "")}.jpg`, { type: "image/jpeg" }) : null), "image/jpeg", 0.9);
        });

        dialog.showModal();
        // El tamaño del recuadro se conoce recién con el diálogo abierto.
        window.requestAnimationFrame(() => { render(); stage.focus({ preventScroll: true }); });
        window.addEventListener("resize", render);
        dialog.addEventListener("close", () => window.removeEventListener("resize", render), { once: true });
    });

    const setFile = (input, file) => {
        try {
            const transfer = new DataTransfer();
            transfer.items.add(file);
            input.files = transfer.files;
            return true;
        } catch {
            return false;
        }
    };

    const showPreview = (input, file) => {
        const form = input.form;
        const preview = form?.querySelector(".profile-preview .avatar, .avatar.large, .avatar.xlarge");
        if (!preview) return;
        const url = URL.createObjectURL(file);
        let image = preview;
        if (preview.tagName !== "IMG") {
            image = make("img", preview.className);
            image.alt = "";
            preview.replaceWith(image);
        }
        image.src = url;
    };

    const adjustButton = (input) => {
        let button = input.parentElement.querySelector(".photo-crop-again");
        if (!button) {
            button = make("button", "button small photo-crop-again", "Ajustar foto");
            button.type = "button";
            button.hidden = true;
            input.insertAdjacentElement("afterend", button);
            button.addEventListener("click", () => edit(input, input._photoOriginal));
        }
        return button;
    };

    const edit = async (input, original) => {
        if (!original) return;
        let loaded;
        try {
            loaded = await loadImage(original);
        } catch {
            return; // El servidor avisa si el archivo no es una imagen válida.
        }
        const cropped = await openEditor(loaded, original.name);
        if (!cropped) {
            if (!input._photoCropped) input.value = "";
            return;
        }
        if (!setFile(input, cropped)) return;
        input._photoCropped = true;
        showPreview(input, cropped);
        adjustButton(input).hidden = false;
    };

    doc.addEventListener("change", (event) => {
        const input = event.target;
        if (!(input instanceof HTMLInputElement) || !input.matches("input[type=file][data-photo-crop]")) return;
        const file = input.files?.[0];
        if (!file || !file.type.startsWith("image/")) return;
        input._photoOriginal = file;
        input._photoCropped = false;
        edit(input, file);
    });
})();
