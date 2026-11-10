const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../../flota/static/flota/keyboard.js'), 'utf8');
function setup() {
    const listeners = {};
    const doc = { activeElement: null, addEventListener: (name, fn) => { listeners[name] = fn; } };
    function node(extra={}) {
        const handlers={};
        return { value:'', dataset:{}, disabled:false, closest:()=>null, getClientRects:()=>[1],
            addEventListener:(name, fn)=>{handlers[name]=fn;}, fire:(type)=>handlers[type]?.(),
            dispatchEvent(event){this.dispatched=event.type;return true;},
            focus(){doc.activeElement=this;handlers.focus?.();}, select(){this.selected=true;},
            setSelectionRange(start,end){this.start=start;this.end=end;}, ...extra };
    }
    const search=node({type:'search', name:'q', value:'camion'});
    const date=node({type:'date',name:'from',value:'2026-11-07'});
    const km=node({value:'206'});
    const action=node({href:'futuro://app/salidas/nueva/',click(){this.clicked=true;}});
    const root={querySelector:()=>null,querySelectorAll:selector=>selector.includes('page-heading')?[action]:[search,date]};
    let dialogs=[];
    doc.querySelector=()=>root;
    doc.querySelectorAll=selector=>selector==='dialog[open]'?dialogs:[km];
    class Event {constructor(type,options){this.type=type;Object.assign(this,options);}}
    vm.runInNewContext(source,{document:doc, window:{location:{href:'futuro://app/'}}, URL, Event});
    function key(key,extra={}) {const event={key,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},...extra};listeners.keydown(event);return event;}
    return {doc,root,search,date,km,action,node,key,listeners,setDialogs:value=>{dialogs=value;}};
}
test('KM: foco al final; escribir y editar en el medio no reescribe ni desplaza el cursor',()=>{
 const x=setup(); x.km.focus(); assert.equal(x.km.start,3);
 x.km.value='206745'; x.km.start=4;x.km.end=4;x.km.fire('input');
 assert.equal(x.km.value,'206745');assert.equal(x.km.start,4);
 x.km.fire('pointerdown');x.km.start=1;x.km.focus();assert.equal(x.km.start,1);x.km.fire('pointerup');
});
test('F2 y Ctrl+N usan la acción de alta visible',()=>{
 for(const [key,opts] of [['F2',{}],['n',{ctrlKey:true}]]){const x=setup();assert.ok(x.key(key,opts).defaultPrevented);assert.ok(x.action.clicked);}
});
test('no abre altas durante escritura, composición, modales o formularios pendientes',()=>{
 for(const mode of ['input','composing','dialog','form']){const x=setup();
 if(mode==='input')x.doc.activeElement=x.node({closest:()=>({})});
 if(mode==='dialog')x.setDialogs([x.root]);
 if(mode==='form')x.root.querySelector=()=>({});
 const event=x.key('n',{ctrlKey:true,isComposing:mode==='composing'});
 assert.equal(event.defaultPrevented,false);assert.equal(x.action.clicked,undefined);}
});
test('Ctrl+F enfoca y selecciona la búsqueda sin modificar su valor',()=>{
 const x=setup();assert.ok(x.key('f',{ctrlKey:true}).defaultPrevented);assert.equal(x.doc.activeElement,x.search);assert.equal(x.search.value,'camion');assert.ok(x.search.selected);
});
test('Esc limpia solo búsqueda y solicita el filtrado existente',()=>{
 const x=setup();x.doc.activeElement=x.search;assert.ok(x.key('Escape').defaultPrevented);assert.equal(x.search.value,'');assert.equal(x.search.dispatched,'input');assert.equal(x.date.value,'2026-11-07');
});
test('Esc prioriza el modal y respeta eventos ya atendidos por selectores',()=>{
 const x=setup();let closed=0;x.setDialogs([{requestClose(){closed++;}}]);x.key('Escape');assert.equal(closed,1);assert.equal(x.search.value,'camion');
 x.key('Escape',{defaultPrevented:true});assert.equal(closed,1);
});
test('sin acción o búsqueda visible no intercepta los atajos',()=>{
 const x=setup();x.root.querySelectorAll=()=>[];for(const key of ['F2','f','Escape'])assert.equal(x.key(key,{ctrlKey:key==='f'}).defaultPrevented,false);
});
