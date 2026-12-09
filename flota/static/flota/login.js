// Extraído de la plantilla para cumplir la CSP (script-src 'self').
const passwordMenus = Array.from(document.querySelectorAll("details.password-panel"));

function setCardActive(menu, active) {
    const card = menu.closest(".user-card");
    if (card) {
        card.classList.toggle("is-active", active);
    }
    if (!active) {
        const passwordInput = menu.querySelector('input[type="password"]');
        if (passwordInput) {
            passwordInput.value = "";
        }
    }
}

passwordMenus.forEach((menu) => {
    menu.addEventListener("toggle", () => {
        if (!menu.open) {
            setCardActive(menu, false);
            return;
        }

        passwordMenus.forEach((otherMenu) => {
            if (otherMenu !== menu) {
                otherMenu.open = false;
                setCardActive(otherMenu, false);
            }
        });

        setCardActive(menu, true);
        const passwordInput = menu.querySelector('input[type="password"]');
        if (passwordInput) {
            window.requestAnimationFrame(() => passwordInput.focus());
        }
    });
});

document.addEventListener("click", (event) => {
    const activeMenu = document.querySelector("details.password-panel[open]");
    if (!activeMenu || activeMenu.contains(event.target)) {
        return;
    }

    activeMenu.open = false;
    setCardActive(activeMenu, false);
});
