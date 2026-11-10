const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../../flota/static/flota/theme.js'),'utf8');
function setup({saved=null,system=false,blocked=false,parentTheme=null}={}) {
 const data={theme:saved},events={},domEvents={},mediaEvents={},labels={},frames=[];
 const root={dataset:{}};
 const button={setAttribute:(key,value)=>labels[key]=value};
 const doc={documentElement:root,querySelectorAll:selector=>selector==='[data-theme-toggle]'?[button]:frames,addEventListener:(name,fn)=>domEvents[name]=fn};
 const win={localStorage:{getItem(){if(blocked)throw Error('blocked');return data.theme;},setItem(key,value){if(blocked)throw Error('blocked');data.theme=value;}},matchMedia:()=>({matches:system,addEventListener:(name,fn)=>mediaEvents[name]=fn}),addEventListener:(name,fn)=>events[name]=fn};
 win.parent=parentTheme?{FuturoTheme:{get:()=>parentTheme}}:win;
 vm.runInNewContext(code,{window:win,document:doc});
 return {root,win,events,domEvents,labels,frames,data,mediaEvents};
}
test('préférence persistée avant DOMContentLoaded et libellés corrects',()=>{
 const h=setup({saved:'dark'});assert.equal(h.root.dataset.theme,'dark');assert.equal(h.labels['aria-label'],'Cambiar a modo claro');
 h.win.FuturoTheme.toggle();assert.equal(h.root.dataset.theme,undefined);assert.equal(h.data.theme,'light');assert.equal(h.labels['aria-label'],'Cambiar a modo oscuro');
 assert.equal(setup({saved:h.data.theme,system:true}).root.dataset.theme,undefined);
});
test('système sans préférence; stockage indisponible ne bloque pas le bouton',()=>{
 assert.equal(setup({system:true}).root.dataset.theme,'dark');
 const h=setup({blocked:true});assert.doesNotThrow(()=>h.win.FuturoTheme.toggle());assert.equal(h.root.dataset.theme,'dark');
});
test('héritage iframe et propagation immédiate',()=>{
 const h=setup({saved:'light',parentTheme:'dark'});assert.equal(h.root.dataset.theme,'dark');
 let applied;h.frames.push({contentWindow:{FuturoTheme:{apply:theme=>applied=theme}}});h.win.FuturoTheme.toggle();assert.equal(applied,'light');
});
test('synchronisation entre fenêtres après changement de préférence',()=>{
 const h=setup({saved:'light'});h.data.theme='dark';h.events.storage({key:'futuro-theme'});assert.equal(h.root.dataset.theme,'dark');
});
