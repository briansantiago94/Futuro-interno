const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const template = fs.readFileSync(path.join(__dirname, '..', '..', 'flota', 'templates', 'flota', 'departure_form.html'), 'utf8');
const script = template.match(/<script>([\s\S]*?)<\/script>/)?.[1];

function element(value = '') {
  const listeners = new Map();
  return {
    value, hidden: false, disabled: false, textContent: '',
    classList: { add() {}, remove() {} },
    addEventListener(name, handler) { listeners.set(name, handler); },
    dispatch(name) { listeners.get(name)?.({ preventDefault() {} }); },
    closest() { return null; },
    querySelector() { return null; },
  };
}

test('el campo oculto de obra no bloquea el KM automático', () => {
  assert.ok(script, 'no se encontró el script del formulario');
  const nodes = Object.fromEntries([
    'id_vehicle', 'id_worksite_choice', 'id_destination_custom', 'id_toll_load',
    'toll-rule-notice', 'toll-load-dialog', 'toll-dialog-vehicle',
    'toll-dialog-worksite', 'toll-load-dialog-input', 'toll-load-dialog-error',
    'toll-load-accept', 'toll-load-back', 'id_departure_km',
    'departure-km-field', 'departure-km-mode',
  ].map((id) => [id, element()]));
  const form = element();
  nodes['id_vehicle'].selectedOptions = [{ textContent: 'FIORINO' }];
  nodes['departure-km-mode'].textContent = 'Solo se exige si el vehículo controla kilometraje.';
  nodes['vehicle-km-data'] = { textContent: JSON.stringify({
    1: { current_km: 137022, tracks_mileage: true, uses_estimated_distance: false },
  }) };
  nodes['toll-rules-data'] = { textContent: '{}' };
  const document = {
    getElementById: (id) => nodes[id],
    querySelector: () => form,
    querySelectorAll: () => [],
  };
  const window = element();
  vm.runInNewContext(script, { document, window, JSON }, { filename: 'departure_form.html' });

  nodes['id_vehicle'].value = '1';
  nodes['id_vehicle'].dispatch('change');
  assert.equal(nodes['id_departure_km'].value, 137022);

  nodes['id_departure_km'].value = '';
  nodes['id_departure_km'].dispatch('input');
  form.dispatch('submit');
  assert.equal(nodes['id_departure_km'].value, '', 'un borrado manual debe respetarse');
});

test('varios destinos con peaje solicitan una sola carga y quitar todos la limpia', () => {
  const nodes = Object.fromEntries([
    'id_vehicle', 'id_worksite_choice', 'id_destination_custom', 'id_toll_load',
    'toll-rule-notice', 'toll-load-dialog', 'toll-dialog-vehicle',
    'toll-dialog-worksite', 'toll-load-dialog-input', 'toll-load-dialog-error',
    'toll-load-accept', 'toll-load-back', 'id_departure_km',
    'departure-km-field', 'departure-km-mode',
  ].map(id => [id, element()]));
  nodes.id_vehicle.value='1';nodes.id_vehicle.selectedOptions=[{textContent:'Vehículo prueba'}];
  nodes.id_destination_custom.value=JSON.stringify([' norte ', 'SUR']);
  nodes['vehicle-km-data']={textContent:'{"1":{"current_km":123,"tracks_mileage":true,"uses_estimated_distance":false}}'};
  nodes['toll-rules-data']={textContent:'{"1":["Norte","Sur"]}'};
  let prompts=0;nodes['toll-load-dialog'].showModal=()=>prompts++;
  nodes['toll-load-dialog'].close=()=>{};nodes['toll-load-dialog-input'].focus=()=>{};
  const form=element();const document={getElementById:id=>nodes[id],querySelector:()=>form,querySelectorAll:()=>[]};
  vm.runInNewContext(script,{document,window:element(),JSON});
  form.dispatch('submit');assert.equal(prompts,1);
  nodes['toll-load-dialog-input'].value='Vacío';nodes['toll-load-accept'].dispatch('click');
  nodes.id_destination_custom.value='["Sur"]';nodes.id_destination_custom.dispatch('change');
  assert.equal(nodes.id_toll_load.value,'Vacío');assert.equal(prompts,1);
  form.dispatch('submit');assert.equal(prompts,1);
  nodes.id_destination_custom.value='[]';nodes.id_destination_custom.dispatch('change');
  assert.equal(nodes.id_toll_load.value,'');assert.equal(nodes['toll-rule-notice'].hidden,true);
  assert.equal(nodes.id_departure_km.value,123);
});
