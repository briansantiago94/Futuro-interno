const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const app = fs.readFileSync(path.join(__dirname, '../../flota/static/flota/app.js'), 'utf8');
const code = app.slice(app.indexOf('    const initializeSidebarModules = '), app.indexOf('    const updateNavigation = '));
function setup() {
    const listeners = {};
    const modules = [0, 1, 2, 3].map(() => {
        const summary = {};
        return {open: true, summary, querySelector: () => summary};
    });
    const doc = {addEventListener: (name, handler) => {listeners[name] = handler;}};
    vm.runInNewContext(code, {nav: {querySelectorAll: () => modules}, doc});
    const click = (module = null, kind = 'summary') => {
        let prevented = false;
        listeners.click({target: {closest: selector => selector === '[data-sidebar-module]' ? module : selector === 'summary' && kind === 'summary' ? module?.summary : selector === 'a[href]' && kind === 'link' ? {} : null}, preventDefault() {prevented = true;}});
        return prevented;
    };
    return {modules, listeners, click};
}
test('todos inician cerrados; un clic abre y otro clic cierra', () => {
    const {modules, click} = setup();
    assert.ok(modules.every(module => !module.open));
    assert.equal(click(modules[0]), true);
    assert.equal(modules[0].open, true);
    click(modules[0]);
    assert.equal(modules[0].open, false);
});
test('abrir un módulo cierra el anterior', () => {
    const {modules, click} = setup();
    click(modules[0]); click(modules[2]);
    assert.deepEqual(modules.map(module => module.open), [false, false, true, false]);
});
test('un clic fuera o en un enlace cierra todos', () => {
    const {modules, click} = setup();
    click(modules[0]); click();
    assert.ok(modules.every(module => !module.open));
    click(modules[2]); click(modules[2], 'link');
    assert.ok(modules.every(module => !module.open));
});
test('el contenido del módulo no cierra; salir con el mouse tampoco', () => {
    const {modules, listeners, click} = setup();
    click(modules[1]); click(modules[1], 'content');
    assert.equal(modules[1].open, true);
    for (const name of ['mouseleave', 'mouseout', 'pointerleave', 'pointerout']) assert.equal(listeners[name], undefined);
});
