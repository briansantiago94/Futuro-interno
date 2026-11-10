const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../flota/static/flota/controls.js'),'utf8');
const code=source.slice(source.indexOf('    const setupCombo ='),source.indexOf('    const setupTime ='));
function setup(isSelect=false){
 let doc;
 class Node{
  constructor(tag='span',className='',text=''){this.tagName=tag.toUpperCase();this.className=className;this.textContent=text;this.children=[];this.dataset={};this.listeners={};this.value='';this.hidden=false;this.attrs={};}
  append(...children){this.children.push(...children);}
  before(node){this.wrapper=node;}
  closest(){return null;}
  addEventListener(type,fn){this.listeners[type]=fn;}
  fire(type,extra={}){const e={type,preventDefault(){this.defaultPrevented=true;},stopPropagation(){},...extra};this.listeners[type]?.(e);return e;}
  dispatchEvent(e){this.fire(e.type,e);}
  setAttribute(name,value){this.attrs[name]=value;}
  removeAttribute(name){delete this.attrs[name];}
  querySelectorAll(){return this.children.filter(child=>child.className==='combo-option');}
  replaceChildren(){this.children=[];}
  scrollIntoView(){} focus(){if(doc.activeElement===this)return;doc.activeElement=this;this.fire('focus');} setCustomValidity(value){this.validity=value;}
 }
 const input=new Node(isSelect?'select':'input');input.dataset.suggestions=JSON.stringify(['Zeta alfa','Alfa reciente','Alfa antigua']);input.options=[{value:'1',textContent:'Vehiculo'}];
 doc={activeElement:null};
 const context={document:doc,sequence:0,element:(...args)=>new Node(...args),button:(text,css)=>new Node('button',css,text),changed:()=>{},setTimeout,Array,JSON};
 vm.runInNewContext(code+';setupCombo(input);',{...context,input});
 const editor=isSelect?input.wrapper.children[1]:input;
 return {input:editor,list:input.wrapper.children.at(-1),type(value){editor.focus();editor.value=value;editor.fire('input');},key(key,extra={}){return editor.fire('keydown',{key,...extra});}};
}
test('lista aparece desde dos caracteres y respeta orden de frecuencia recibido',()=>{const x=setup();x.input.focus();assert.ok(x.list.hidden);x.type('a');assert.ok(x.list.hidden);x.key('ArrowDown');assert.ok(x.list.hidden);x.type('al');assert.equal(x.list.hidden,false);assert.deepEqual(x.list.children.map(n=>n.textContent),['Zeta alfa','Alfa reciente','Alfa antigua']);});
test('flechas y Enter eligen una sugerencia',()=>{const x=setup();x.type('al');x.key('ArrowDown');x.key('ArrowDown');assert.ok(x.key('Enter').defaultPrevented);assert.equal(x.input.value,'Alfa reciente');assert.ok(x.list.hidden);});
test('Tab acepta la opcion marcada y conserva avance nativo',()=>{const x=setup();x.type('al');x.key('ArrowUp');assert.equal(x.key('Tab').defaultPrevented,undefined);assert.equal(x.input.value,'Alfa antigua');assert.ok(x.list.hidden);});
test('valor nuevo no se fuerza ni se invalida; Esc conserva texto',()=>{const x=setup();x.type('al');assert.equal(x.key('Enter').defaultPrevented,undefined);assert.equal(x.input.value,'al');x.type('Alfa totalmente nueva');x.key('Tab');assert.equal(x.input.value,'Alfa totalmente nueva');assert.equal(x.input.validity,undefined);assert.ok(x.key('Escape').defaultPrevented);assert.equal(x.input.value,'Alfa totalmente nueva');assert.ok(x.list.hidden);});
test('selector de vehículos conserva apertura sin escribir',()=>{const x=setup(true);x.input.focus();assert.equal(x.list.hidden,false);});
