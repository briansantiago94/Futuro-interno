(() => {
    // Sin listado de perfiles: un único formulario de usuario y contraseña.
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
