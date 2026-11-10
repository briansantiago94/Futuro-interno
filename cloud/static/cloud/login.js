(() => {
    const menus = Array.from(document.querySelectorAll('.password-panel'));
    const closeMenu = (menu) => {
        menu.open = false;
        menu.closest('.user-card').classList.remove('is-active');
        menu.querySelector('[name="password"]').value = '';
    };
    menus.forEach((menu) => {
        menu.addEventListener('toggle', () => {
            menu.closest('.user-card').classList.toggle('is-active', menu.open);
            if (!menu.open) { menu.querySelector('[name="password"]').value = ''; return; }
            menus.filter((other) => other !== menu).forEach(closeMenu);
            menu.querySelector('[name="password"]').focus();
        });
    });
    document.addEventListener('click', (event) => {
        menus.filter((menu) => menu.open && !menu.contains(event.target)).forEach(closeMenu);
    });
    document.querySelectorAll('.login-form').forEach((form) => {
        form.addEventListener('submit', () => {
            const button = form.querySelector('button');
            button.disabled = true;
            button.textContent = 'Ingresando…';
            form.setAttribute('aria-busy', 'true');
        });
    });
    window.addEventListener('pageshow', () => {
        document.querySelectorAll('.login-form').forEach((form) => {
            form.removeAttribute('aria-busy');
            const button = form.querySelector('button');
            button.disabled = false;
            button.textContent = 'Entrar';
        });
    });
})();
