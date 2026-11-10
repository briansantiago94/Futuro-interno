(() => {
    const desktop = window.desktopApp;
    const root = document.documentElement;
    if (!desktop || root.dataset.desktopShell) return;
    const platform = desktop.platform || 'win32';
    root.dataset.desktopShell = platform;
    // Linux usa el marco nativo del escritorio: la barra propia queda oculta.
    if (platform === 'linux') return;

    let titlebar = document.querySelector('[data-desktop-titlebar]');
    if (!titlebar) {
        // Páginas sin la plantilla base (errores, avisos): la barra permite mover y cerrar la ventana.
        document.body.insertAdjacentHTML('afterbegin', '<div class="desktop-titlebar" data-desktop-titlebar aria-label="Controles de ventana"><div class="desktop-titlebar-brand"><span class="desktop-titlebar-logo"><img src="/static/flota/brand-logo.png" alt=""></span><span>Futuro Construcciones</span></div><div class="desktop-window-controls"><button class="desktop-window-button minimize" type="button" data-window-action="minimize" aria-label="Minimizar" title="Minimizar"><span></span></button><button class="desktop-window-button maximize" type="button" data-window-action="maximize" aria-label="Maximizar" title="Maximizar"><span></span></button><button class="desktop-window-button close" type="button" data-window-action="close" aria-label="Cerrar" title="Cerrar"><span></span></button></div></div>');
        titlebar = document.querySelector('[data-desktop-titlebar]');
    }
    root.classList.add('desktop-shell');
    // Sin marco nativo, la barra es la única forma de mover la ventana: no depende de la hoja general.
    const style = document.createElement('style');
    style.textContent = '.desktop-titlebar{-webkit-app-region:drag}'
        + '.desktop-titlebar button,.desktop-window-controls{-webkit-app-region:no-drag}';
    document.head.append(style);

    if (platform === 'darwin') {
        // macOS dibuja sus propios botones (semáforos) sobre la barra y redondea la ventana.
        root.classList.add('desktop-mac');
        const controls = titlebar.querySelector('.desktop-window-controls');
        if (controls) controls.remove();
        style.textContent += 'html.desktop-mac body{border:0;border-radius:0}'
            + 'html.desktop-mac .desktop-titlebar{border-radius:0;padding-left:84px}';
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
