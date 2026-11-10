const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../flota/static/flota/strict-sync.js'), 'utf8');
function setup(status = 200) {
  const fields = [{ value: 'revision-actual' }, { value: 'revision-anterior' }];
  const window = { fetch: async () => ({ ok: status < 400, status, headers: { get: () => 'revision-nueva' } }) };
  vm.runInNewContext(source, { window, document: { querySelectorAll: () => fields } });
  return { fields, window, body: new URLSearchParams({ _futuro_revision: 'revision-actual' }) };
}
test('el guardado propio actualiza solo formularios con su misma revisión', async () => {
  const h = setup(); await h.window.fetch('/guardar/', { method: 'POST', body: h.body });
  assert.equal(h.fields[0].value, 'revision-nueva');
  assert.equal(h.fields[1].value, 'revision-anterior');
});
test('un conflicto no reenvía ni rejuvenece un formulario obsoleto', async () => {
  const h = setup(409); await h.window.fetch('/guardar/', { method: 'POST', body: h.body });
  assert.equal(h.fields[0].value, 'revision-actual');
});
test('un GET nunca autoriza formularios con datos anteriores', async () => {
  const h = setup(); await h.window.fetch('/lista/');
  assert.equal(h.fields[0].value, 'revision-actual');
});
