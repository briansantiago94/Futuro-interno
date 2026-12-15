/* Botón "Con basura": marca que se tocó para animar también al desactivarlo
   (al cargar una edición ya marcada no se anima). */
(() => {
    "use strict";
    document.addEventListener("change", (event) => {
        const input = event.target;
        if (!(input instanceof HTMLInputElement)) return;
        const toggle = input.closest(".trash-toggle");
        if (!toggle) return;
        // Reiniciar la animación aunque se toque varias veces seguidas.
        toggle.classList.remove("was-toggled");
        void toggle.offsetWidth;
        toggle.classList.add("was-toggled");
    });
})();
