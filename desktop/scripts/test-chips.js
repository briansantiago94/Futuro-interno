const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const app = fs.readFileSync(path.join(__dirname, '../../flota/static/flota/app.js'), 'utf8');
const code = app.slice(app.indexOf('    const initializeChips = '), app.indexOf('    const initializeStatusForms = '));
class Node {
  constructor(tag = 'span') { this.tagName = tag; this.children = []; this.dataset = {}; this.listeners = {}; this.value = ''; this.hidden = false; this.disabled = false; this.required = false; }
  append(...nodes) { this.children.push(...nodes); }
  after(node) { this.next = node; }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  dispatchEvent(event) { for (const fn of this.listeners[event.type] || []) fn(event); }
  fire(type, details = {}) { const event = {type, key: '', preventDefault() {this.prevented = true;}, stopImmediatePropagation(){}, ...details}; this.dispatchEvent(event); return event; }
  closest() { return {querySelector: () => ({textContent: 'Remitos'})}; }
  focus() { this.focused = true; }
  setRangeText(text, start, end) { this.value = this.value.slice(0,start) + text + this.value.slice(end); }
}
function setup(type='remits', value='', suggestions=null) {
  const source = new Node('textarea'); source.dataset.chips = type; source.id = 'id_test'; source.value=value; source.form = new Node('form');
  if(suggestions)source.dataset.suggestions=JSON.stringify(suggestions);
  const doc = {querySelectorAll: selector => selector === '[data-chips]' ? [source] : [], createElement: tag=>new Node(tag)};
  const context = {doc, document:doc, window:{FuturoControls:{initialize(box){ const editor=box.children[1].children[0]; editor.dataset.comboReady='true'; editor.addEventListener('keydown',event=>{if(event.key==='Enter'){editor.value=JSON.parse(editor.dataset.suggestions)[0];event.preventDefault();}}); }}}, Event:class {constructor(type) {this.type=type;}}};
  vm.runInNewContext(code + '\ninitializeChips(doc);',context);
  const [box,add,message]=source.next.children;
  const [list,row]=box.children;
  return {source,list,box,wrapper:source.next,editor:row.children[0],add,message,context};
}
test('remitos: Enter agrega sin enviar; + abre otra entrada y × elimina',()=>{
  const s=setup(); s.editor.value='r-1'; assert.equal(s.editor.fire('keydown',{key:'Enter'}).prevented,true);
  assert.equal(s.source.value,'["R-1"]'); assert.equal(s.editor.hidden,true);
  s.add.fire('click'); assert.equal(s.editor.hidden,false);
  s.editor.value='R-2';s.add.fire('click');assert.equal(s.list.children.length,2);
  s.list.children[0].children[1].fire('click');assert.equal(s.source.value,'["R-2"]');
});
test('remitos: espacios/comas en teclado, pegado y entrada; máximo diez',()=>{
  const s=setup(); assert.equal(s.editor.fire('keydown',{key:' '}).prevented,true);
  assert.equal(s.editor.fire('keydown',{key:','}).prevented,true);
  s.editor.value='a b,c';s.editor.fire('input');assert.equal(s.editor.value,'abc');
  s.editor.value='';s.editor.selectionStart=0;s.editor.selectionEnd=0;
  s.editor.fire('paste',{clipboardData:{getData:()=> 'x , y\tz'}});assert.equal(s.editor.value,'xyz');
  for(let i=0;i<10;i++){s.editor.hidden=false;s.editor.value=String(i);s.add.fire('click');}
  assert.equal(JSON.parse(s.source.value).length,10);assert.equal(s.add.disabled,true);
  s.editor.hidden=false;s.editor.value='11';s.add.fire('click');assert.equal(JSON.parse(s.source.value).length,10);
});
test('choferes y destinos: conserva espacios, envía texto pendiente y no duplica al reinicializar',()=>{
  const s=setup('names','Persona anterior');s.editor.value='Persona Nueva';s.source.form.fire('submit');
  assert.deepEqual(JSON.parse(s.source.value),['Persona anterior','Persona Nueva']);
  vm.runInNewContext('initializeChips(doc);',s.context);
  assert.equal(s.source.form.listeners.submit.length,1);
});
test('las etiquetas se insertan como texto, sin interpretar HTML',()=>{
  const s=setup('names');s.editor.value='<img src=x onerror=alert(1)>';s.add.fire('click');
  assert.equal(s.list.children[0].children[0].textContent,'<img src=x onerror=alert(1)>');
  assert.equal(s.list.children[0].children[0].innerHTML,undefined);
});

test('choferes y obras usan el selector compartido y Enter confirma la sugerencia completa',()=>{
 const s=setup('names','',['Fernando S.']);
 assert.equal(s.editor.dataset.comboReady,'true');
 assert.equal(s.editor.list,undefined);
 s.editor.value='f';s.editor.fire('keydown',{key:'Enter'});
 assert.deepEqual(JSON.parse(s.source.value),['Fernando S.']);
});

test('el botón es hermano del cuadro; lista y entrada permanecen dentro del campo',()=>{
 const s=setup();
 assert.equal(s.wrapper.className,'chips-field-wrapper');
 assert.equal(s.box.className,'chips-control');
 assert.equal(s.add.className,'chips-add-button');
 assert.equal(s.wrapper.children[1],s.add);
 assert.equal(s.box.children[0],s.list);
 assert.equal(s.box.children[1].children[0],s.editor);
 assert.equal(s.box.children[1].children.length,1);
});
