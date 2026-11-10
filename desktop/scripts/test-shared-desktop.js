const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../..');

function mainFor(account) {
  const paths = { appData: path.join(root, 'synthetic', account, 'Roaming') };
  const noop = () => {};
  const electron = {
    app: { isPackaged: true, setAppUserModelId: noop, setPath: (key, value) => { paths[key] = value; },
      getPath: key => paths[key], requestSingleInstanceLock: () => false, exit: noop },
    protocol: { registerSchemesAsPrivileged: noop },
  };
  const context = vm.createContext({ require: name => name === 'electron' ? electron : require(name),
    process: { platform: 'win32', env: { ProgramData: path.join(root, 'synthetic', 'ProgramData') } },
    __dirname: path.join(root, 'desktop/electron'), console, Buffer, setInterval, clearInterval, setTimeout, clearTimeout });
  vm.runInContext(fs.readFileSync(path.join(root, 'desktop/electron/main.js'), 'utf8'), context);
  return { paths, business: vm.runInContext('runtimePaths().data', context) };
}

test('Garita y Santiago comparten datos y conservan perfiles de sesión distintos', () => {
  const garita = mainFor('Garita'), santiago = mainFor('Santiago');
  assert.equal(garita.business, santiago.business);
  assert.notEqual(garita.paths.userData, santiago.paths.userData);
  assert.notEqual(garita.business, garita.paths.userData);
  assert.equal(path.basename(garita.business), 'FuturoConstrucciones');
});

test('los cambios externos bloquean el formulario y fuerzan la recarga', () => {
  let notify, submit, reloads = 0;
  const titlebar = { querySelector: () => null, addEventListener() {} };
  const classes = new Set();
  const document = {
    documentElement: { dataset: {}, classList: { add(name) { classes.add(name); }, toggle() {} } },
    querySelector: selector => selector === '[data-desktop-titlebar]' ? titlebar : null,
    addEventListener: (name, fn, capture) => { if (name === 'submit') { submit = fn; assert.equal(capture, true); } },
  };
  const window = { desktopApp: { platform: 'win32', onDataChanged: fn => { notify = fn; },
    windowState: () => Promise.resolve({}), onWindowState() {} }, location: { href: 'futuro://app/vehiculos/nuevo/', replace(url) { assert.equal(url, this.href); reloads++; } } };
  vm.runInNewContext(fs.readFileSync(path.join(root, 'flota/static/flota/desktop-shell.js'), 'utf8'), { document, window });
  notify();
  assert(classes.has('is-data-stale'));
  assert.equal(reloads, 1);
  let prevented = false, stopped = false;
  submit({ preventDefault() { prevented = true; }, stopImmediatePropagation() { stopped = true; } });
  assert(prevented && stopped);
});

test('NSIS mantiene identidad, instala para todos y conserva instalaciones anteriores por usuario', () => {
  const config = JSON.parse(fs.readFileSync(path.join(root, 'desktop/package.json')));
  assert.equal(config.build.appId, 'ar.com.futuroconstrucciones.gestion');
  assert.equal(config.build.nsis.perMachine, true);
  assert.equal(config.build.nsis.allowToChangeInstallationDirectory, false);
  assert.equal(config.build.nsis.deleteAppDataOnUninstall, false);
  const section = fs.readFileSync(path.join(root, 'desktop/build/installSection.nsh'), 'utf8');
  assert(!section.includes('uninstallOldVersion HKEY_CURRENT_USER'));
  assert(section.includes('uninstallOldVersion SHELL_CONTEXT'));
});
