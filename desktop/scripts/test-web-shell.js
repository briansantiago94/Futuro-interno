// Prueba sin Electron: carga electron/main.js con un módulo "electron" de reemplazo y revisa
// que la ventana abra la web publicada, deje afuera otros sitios y muestre el aviso sin conexión.
// Uso: node scripts/test-web-shell.js (también lo corre flota/test_js_escritorio.py).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const WEB = 'https://futurogarita.vercel.app/';

function boot({ packaged = true, env = {}, webRequest } = {}) {
  const events = {}, contentsEvents = {}, handlers = {}, opened = [], loads = [];
  let windowOpen, ready;
  const intervals = [];
  class BrowserWindow {
    constructor(options) {
      this.options = options;
      BrowserWindow.last = this;
      this.webContents = {
        id: 1,
        on: (name, fn) => { contentsEvents[name] = fn; },
        setWindowOpenHandler: (fn) => { windowOpen = fn; },
        send() {},
        getURL: () => loads.at(-1)?.url || '',
      };
    }
    on(name, fn) { events[name] = fn; }
    once(name, fn) { events[name] = fn; }
    isDestroyed() { return false; }
    isMaximized() { return false; }
    loadURL(url) { loads.push({ type: 'url', url }); return Promise.resolve(); }
    loadFile(file) { loads.push({ type: 'file', url: file }); return Promise.resolve(); }
  }
  const app = {
    isPackaged: packaged, setAppUserModelId() {}, setPath() {}, getPath: () => '/tmp/futuro-prueba', getVersion: () => '2.0.0',
    requestSingleInstanceLock: () => true, on() {}, whenReady: () => ({ then: (fn) => { ready = fn; } }), setAboutPanelOptions() {},
  };
  const session = { defaultSession: { setPermissionRequestHandler() {}, setPermissionCheckHandler() {}, fetch: async () => ({ ok: false }), webRequest } };
  const electron = {
    app, BrowserWindow, session,
    Menu: { setApplicationMenu() {}, buildFromTemplate: (value) => value },
    ipcMain: { handle: (name, fn) => { handlers[name] = fn; } },
    shell: { openExternal: async (url) => { opened.push(url); } },
  };
  const context = vm.createContext({
    require: (name) => (name === 'electron' ? electron : require(name)),
    process: { platform: 'win32', arch: 'x64', env },
    __dirname: path.join(__dirname, '..', 'electron'),
    console, URL, Buffer, setTimeout, clearTimeout,
    setInterval: (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; }, clearInterval() {},
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'electron', 'main.js'), 'utf8'), context);
  ready();
  return { loads, opened, handlers, intervals, contentsEvents, windowOpen: (url) => windowOpen({ url }), window: BrowserWindow.last };
}

test('abre la web publicada con aislamiento y sin integrar Node', () => {
  const h = boot();
  assert.equal(h.loads[0].url, WEB);
  const prefs = h.window.options.webPreferences;
  assert.equal(prefs.contextIsolation, true);
  assert.equal(prefs.nodeIntegration, false);
  assert.equal(prefs.sandbox, true);
});

test('la app instalada ignora FUTURO_WEB_URL; en desarrollo se puede cambiar', () => {
  assert.equal(boot({ env: { FUTURO_WEB_URL: 'https://otro.example/' } }).loads[0].url, WEB);
  assert.equal(boot({ packaged: false, env: { FUTURO_WEB_URL: 'http://127.0.0.1:8765/' } }).loads[0].url, 'http://127.0.0.1:8765/');
});

test('otros sitios se abren en el navegador y no dentro de la ventana', () => {
  const h = boot();
  let prevented = false;
  h.contentsEvents['will-navigate']({ preventDefault: () => { prevented = true; } }, 'https://accounts.google.com/o/oauth2');
  assert.equal(prevented, true);
  assert.deepEqual(h.opened, ['https://accounts.google.com/o/oauth2']);
  prevented = false;
  h.contentsEvents['will-navigate']({ preventDefault: () => { prevented = true; } }, `${WEB}historial/`);
  assert.equal(prevented, false);
  h.contentsEvents['will-navigate']({ preventDefault() {} }, 'file:///C:/Windows/win.ini');
  assert.equal(h.opened.length, 1, 'un archivo local nunca se abre');
});

test('las ventanas nuevas de la web quedan en la misma ventana', () => {
  const h = boot();
  assert.equal(h.windowOpen(`${WEB}reportes/`).action, 'deny');
  assert.equal(h.loads.at(-1).url, `${WEB}reportes/`);
  h.windowOpen('https://example.com/');
  assert.deepEqual(h.opened, ['https://example.com/']);
});

test('sin internet muestra el aviso local y reintenta solo', () => {
  const h = boot();
  h.contentsEvents['did-fail-load']({}, -3, 'ABORTED', WEB, true);
  assert.equal(h.loads.length, 1, 'una navegación cancelada no es un corte');
  h.contentsEvents['did-fail-load']({}, -106, 'INTERNET_DISCONNECTED', WEB, true);
  assert.equal(h.loads.at(-1).type, 'file');
  assert.match(h.loads.at(-1).url, /sin-conexion\.html$/);
  assert.equal(h.intervals.at(-1).ms, 15000);
  h.handlers['desktop:retry']({ sender: h.window.webContents });
  assert.equal(h.loads.at(-1).url, WEB);
});

test('imprimir sólo responde a la web publicada', async () => {
  const h = boot();
  const otherFrame = { sender: h.window.webContents, senderFrame: { url: 'https://example.com/' } };
  assert.equal((await h.handlers['desktop:print-html'](otherFrame, '<p>x</p>')).ok, false);
});

test('envía el número de equipo cifrado sólo a la web propia', () => {
  const crypto = require('node:crypto');
  const listeners = [];
  const childProcess = require('node:child_process');
  const original = childProcess.execFileSync;
  childProcess.execFileSync = () => '    MachineGuid    REG_SZ    1234ABCD-0000-1111-2222-333344445555\r\n';
  try {
    const h = boot({ webRequest: { onBeforeSendHeaders: (filter, fn) => listeners.push({ filter, fn }) } });
    assert.ok(h);
  } finally {
    childProcess.execFileSync = original;
  }
  assert.equal(listeners.length, 1);
  assert.equal(JSON.stringify(listeners[0].filter.urls), JSON.stringify(['https://futurogarita.vercel.app/*']));
  let sent;
  listeners[0].fn({ requestHeaders: { Accept: '*/*' } }, (value) => { sent = value.requestHeaders; });
  const expected = crypto.createHash('sha256').update('futuro-equipo:1234abcd-0000-1111-2222-333344445555').digest('hex');
  assert.equal(sent['X-Futuro-Equipo'], expected);
  assert.equal(sent.Accept, '*/*');
  assert.ok(!JSON.stringify(sent).includes('1234ABCD'), 'nunca sale el identificador original');
});
