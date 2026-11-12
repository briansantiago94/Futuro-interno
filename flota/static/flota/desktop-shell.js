(() => {
    const desktop = window.desktopApp;
    const root = document.documentElement;
    if (!desktop || root.dataset.desktopShell) return;
    document.body.dataset.desktopShell = 'true';
    const platform = desktop.platform || 'win32';
    root.dataset.desktopShell = platform;
    // Linux usa el marco nativo del escritorio: la barra propia queda oculta.
    if (platform === 'linux') return;

    let titlebar = document.querySelector('[data-desktop-titlebar]');
    if (!titlebar) {
        // Páginas sin la plantilla base (errores, avisos): la barra permite mover y cerrar la ventana.
        document.body.insertAdjacentHTML('afterbegin', '<div class="desktop-titlebar" data-desktop-titlebar aria-label="Controles de ventana"><div class="desktop-titlebar-brand"><span class="desktop-titlebar-logo"><img src="/static/flota/brand-logo.png" alt=""></span><span>Futuro Construcciones</span></div><div class="desktop-window-controls"><button class="desktop-window-button minimize" type="button" data-window-action="minimize" aria-label="Minimizar" title="Minimizar"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M5 12h14"/></svg></button><button class="desktop-window-button maximize" type="button" data-window-action="maximize" aria-label="Maximizar" title="Maximizar"><svg class="window-icon-maximize" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><rect x="5" y="5" width="14" height="14" rx="1"/></svg><svg class="window-icon-restore" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M9 5V4h11v11h-1"/><rect x="4" y="9" width="11" height="11" rx="1"/></svg></button><button class="desktop-window-button close" type="button" data-window-action="close" aria-label="Cerrar" title="Cerrar"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="m6 6 12 12M18 6 6 18"/></svg></button></div></div>');
        titlebar = document.querySelector('[data-desktop-titlebar]');
    }
    root.classList.add('desktop-shell');
    if (desktop.onDataChanged) desktop.onDataChanged(() => {
        root.classList.add('is-data-stale');
        document.addEventListener('submit', (event) => {
            event.preventDefault();
            event.stopImmediatePropagation();
        }, true);
        const target = window.top || window;
        target.location.replace(target.location.href);
    });
    if (platform === 'darwin') {
        // macOS dibuja sus propios botones (semáforos) sobre la barra y redondea la ventana.
        root.classList.add('desktop-mac');
        const controls = titlebar.querySelector('.desktop-window-controls');
        if (controls) controls.remove();
        return;
    }

    const setWindowState = (state) => {
        const maximized = Boolean(state && state.maximized);
        root.classList.toggle('desktop-maximized', maximized);
        const button = titlebar.querySelector('[data-window-action="maximize"]');
        if (button) {
            button.setAttribute('aria-label', maximized ? 'Restaurar' : 'Maximizar');
            button.title = maximized ? 'Restaurar' : 'Maximizar';
        }
    };

    titlebar.addEventListener('click', (event) => {
        const button = event.target.closest('[data-window-action]');
        if (!button) return;
        desktop.windowControl(button.dataset.windowAction).then((maximized) => {
            if (button.dataset.windowAction === 'maximize') setWindowState({ maximized });
        });
    });
    titlebar.addEventListener('dblclick', (event) => {
        if (event.target.closest('button')) return;
        desktop.windowControl('maximize').then((maximized) => setWindowState({ maximized }));
    });

    desktop.windowState().then(setWindowState);
    desktop.onWindowState(setWindowState);
})();
