const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const app=fs.readFileSync(path.join(__dirname,'../../flota/static/flota/app.js'),'utf8');
const code=app.slice(app.indexOf('    const updateElapsedTimes = '),app.indexOf('    /* Avisos: éxito'));
function setup(){
 let now=new Date('2026-11-06T12:00:00Z');const nodes=[],events={},windowEvents={};let timer;
 const doc={hidden:false,querySelectorAll:()=>nodes,addEventListener:(name,fn)=>events[name]=fn};
 const window={FuturoControls:{time:{now:()=>now}},setInterval:(fn,delay)=>{timer={fn,delay};},addEventListener:(name,fn)=>windowEvents[name]=fn};
 const context={doc,window,Date,Number};vm.runInNewContext(code,context);
 const add=value=>{const node={dataset:{elapsedSince:value},textContent:'Servidor'};nodes.push(node);return node;};
 return {add,doc,events,windowEvents,timer,update:()=>vm.runInNewContext('updateElapsedTimes()',context),advance:minutes=>now=new Date(now.getTime()+minutes*60000)};
}
test('actualiza al minuto y conserva singular/plural',()=>{const h=setup(),node=h.add('2026-11-06T11:59:00Z');h.update();assert.equal(node.textContent,'Hace 1 minuto');assert.equal(h.timer.delay,60000);h.advance(1);h.timer.fn();assert.equal(node.textContent,'Hace 2 minutos');});
test('horas, días y zona horaria se calculan por instante',()=>{const h=setup();const a=h.add('2026-11-06T06:45:00-03:00'),b=h.add('2026-11-05T10:00:00Z');h.update();assert.equal(a.textContent,'Hace 2 horas, 15 minutos');assert.equal(b.textContent,'Hace 1 día, 2 horas');});
test('fechas futuras o inválidas no muestran valores negativos',()=>{const h=setup(),a=h.add('2026-11-06T13:00:00Z'),b=h.add('inválida');h.update();assert.equal(a.textContent,'Hace menos de un minuto');assert.equal(b.textContent,'Servidor');});
test('recupera el tiempo al volver a una pestaña en segundo plano',()=>{const h=setup(),node=h.add('2026-11-06T11:59:00Z');h.update();h.advance(60);h.events.visibilitychange();assert.equal(node.textContent,'Hace 1 hora, 1 minuto');h.advance(1);h.windowEvents.pageshow();assert.equal(node.textContent,'Hace 1 hora, 2 minutos');});
