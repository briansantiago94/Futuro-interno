// Prueba sin Electron: carga electron/main.js con un módulo "electron" de reemplazo y revisa cómo
// entrega las redirecciones de un POST a una navegación y a un fetch de app.js.
// Uso: node scripts/test-redirects.js (también lo corre flota/test_js_escritorio.py).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const mainFile = path.resolve(__dirname, '..', 'electron', 'main.js');
const appFile = path.resolve(__dirname, '..', '..', 'flota', 'static', 'flota', 'app.js');

function loadMain() {
  const noop = () => {};
  const electron = {
    app: {
      isPackaged: false, setAppUserModelId: noop, setPath: noop, getPath: () => __dirname, getVersion: () => '0.0.0',
      requestSingleInstanceLock: () => false, exit: noop, on: noop, whenReady: () => new Promise(noop),
    },
    protocol: { registerSchemesAsPrivileged: noop, handle: noop },
    BrowserWindow: class {}, Menu: {}, session: {}, ipcMain: {}, dialog: {},
  };
  const context = vm.createContext({
    require: (name) => (name === 'electron' ? electron : require(name)),
    process: { platform: process.platform, env: {}, stdout: { write: noop }, stderr: { write: noop } },
    __dirname: path.dirname(mainFile), Buffer, URL, Headers, Response, setTimeout, clearTimeout, setInterval, clearInterval, console,
  });
  vm.runInContext(fs.readFileSync(mainFile, 'utf8'), context, { filename: mainFile });
  return context;
}

const main = loadMain();
const redirect = (location) => ({ status: 302, headers: [['Location', location], ['Set-Cookie', 'messages=x; Path=/']], body: Buffer.alloc(0) });
const post = (headers = {}) => new Request('futuro://app/accesos/2/salida/', { method: 'POST', headers });
const destination = 'futuro://app/accesos/?q=a&b="<x>"';

test('una navegación recibe el documento que completa la redirección', async () => {
  const response = main.buildResponse(post(), redirect(destination));
  const body = await response.text();
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('x-futuro-redirect'), destination);
  assert.match(body, /<script>window\.location\.replace\(/);
  assert.ok(body.includes('<meta name="futuro-redirect" content="futuro://app/accesos/?q=a&amp;b=&quot;&lt;x&gt;&quot;">'));
  assert.ok(!body.includes('"<x>"'), 'el destino no puede cerrar el script ni el atributo');
});

test('un fetch de app.js recibe el destino sin script', async () => {
  const response = main.buildResponse(post({ 'X-Requested-With': 'XMLHttpRequest' }), redirect(destination));
  const body = await response.text();
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('x-futuro-redirect'), destination);
  assert.equal(response.headers.get('cache-control'), 'no-store');
  assert.doesNotMatch(body, /<script/);
  assert.match(body, /<meta name="futuro-redirect" content="futuro:\/\/app\/accesos\//);
});

test('Sec-Fetch-Mode, si llega, decide antes que X-Requested-With', () => {
  assert.equal(main.isFetchRequest(post({ 'Sec-Fetch-Mode': 'cors' })), true);
  assert.equal(main.isFetchRequest(post({ 'Sec-Fetch-Mode': 'navigate', 'X-Requested-With': 'XMLHttpRequest' })), false);
  assert.equal(main.isFetchRequest(post()), false);
});

test('los GET y las respuestas sin redirección pasan sin cambios', async () => {
  const get = main.buildResponse(new Request('futuro://app/'), redirect('futuro://app/ingresar/'));
  assert.equal(get.status, 302);
  assert.equal(get.headers.get('location'), 'futuro://app/ingresar/');
  assert.equal(get.headers.get('set-cookie'), null);
  const page = main.buildResponse(post({ 'X-Requested-With': 'XMLHttpRequest' }), { status: 200, headers: [['Content-Type', 'text/html']], body: Buffer.from('<main class="page"></main>') });
  assert.equal(page.headers.get('x-futuro-redirect'), null);
  assert.equal(await page.text(), '<main class="page"></main>');
});

test('app.js marca sus fetch y reconoce la cabecera y el meta de main.js', () => {
  const source = fs.readFileSync(appFile, 'utf8');
  assert.ok(source.includes('response.headers.get("x-futuro-redirect")'));
  assert.ok(source.includes('meta[name="futuro-redirect"]'));
  assert.match(source, /method: "POST", body: formDataWith\(form, submitter\), credentials: "same-origin", headers: \{ "X-Requested-With": "XMLHttpRequest" \}/);
});
