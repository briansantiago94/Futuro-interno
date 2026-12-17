// App de escritorio: Google se abre en el navegador de la PC (la app lo manda afuera).
// Esta pantalla espera a que se autorice allá y sigue sola.
(function () {
  var main = document.querySelector('[data-google-app]');
  if (!main) return;
  var status = main.querySelector('[data-google-status]');
  var next = main.getAttribute('data-next') || '/usuarios/';
  var started = Date.now();
  window.location.href = main.getAttribute('data-google-url');
  function check() {
    if (Date.now() - started > 5 * 60 * 1000) {
      if (status) status.textContent = 'La verificación venció. Tocá “Abrir Google otra vez” o volvé a empezar.';
      return;
    }
    fetch(main.getAttribute('data-status-url'), { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) { return response.ok ? response.json() : {}; })
      .then(function (data) {
        if (data && data.verificado) {
          if (status) status.textContent = 'Verificado. Volviendo…';
          window.location.replace(next);
        } else {
          window.setTimeout(check, 2000);
        }
      })
      .catch(function () { window.setTimeout(check, 3000); });
  }
  window.setTimeout(check, 2000);
}());
