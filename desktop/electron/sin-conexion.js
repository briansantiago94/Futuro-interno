(() => {
  const desktop = window.desktopApp;
  if (!desktop) return;
  const barra = document.querySelector('[data-barra]');
  if (desktop.platform === 'darwin') {
    barra.classList.add('mac');
    document.querySelector('[data-controles]').remove();
  } else if (desktop.platform === 'linux') {
    barra.remove();
  } else {
    barra.addEventListener('click', (event) => {
      const button = event.target.closest('[data-accion]');
      if (button) desktop.windowControl(button.dataset.accion);
    });
  }
  const estado = document.querySelector('[data-estado]');
  document.querySelector('[data-reintentar]').addEventListener('click', () => {
    estado.textContent = 'Intentando conectar…';
    desktop.retry();
  });
})();
