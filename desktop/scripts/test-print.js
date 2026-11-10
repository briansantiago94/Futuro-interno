const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../electron/main.js'),'utf8');
const start=source.indexOf('async function printHtmlDocument('),code=source.slice(start,source.indexOf('\nfunction registerHandlers()',start));
function harness(mode='success') {
 const windows=[],documents=new Map();let policy,permission,permissionCheck;
 const printSession={webRequest:{onBeforeRequest(fn){policy=fn;}},setPermissionRequestHandler(fn){permission=fn;},setPermissionCheckHandler(fn){permissionCheck=fn;}};
 const calls=[];
 const session={fromPartition(partition,options){assert.equal(partition,'futuro-print');assert.equal(options.cache,false);return printSession;}};
 const allowed=details=>{let result;policy(details,value=>result=value);return !result.cancel;};
 class Window {
  constructor(options){this.options=options;this.id=windows.length+1;windows.push(this);this.closed=false;this.webContents={id:this.id,on(){},setWindowOpenHandler:fn=>this.open=fn,print:(options,cb)=>{calls.push(options);if(mode==='cancel')cb(false,'cancelled');else if(mode==='failure')cb(false,'Printer unavailable');else cb(true);}};}
  async loadURL(url){this.url=url;this.blockedDuringLoad=[{webContentsId:this.id,url:'https://example.com/',resourceType:'mainFrame'},{webContentsId:this.id,url:'file:///secret',resourceType:'mainFrame'},{webContentsId:this.id,url,resourceType:'image'},{webContentsId:this.id+100,url,resourceType:'mainFrame'},{webContentsId:this.id,url:url+'#other',resourceType:'mainFrame'}].every(details=>!allowed(details));if(mode==='load-error')throw Error('private-report-content '+url);assert.equal(allowed({webContentsId:this.id,url,resourceType:'mainFrame'}),true);}
  isDestroyed(){return this.closed;} close(){this.closed=true;}
 }
 const print=new Function('BrowserWindow','session','mainWindow','printDocuments',code+';return printHtmlDocument;')(Window,session,null,documents);
 return {print,windows,documents,printSession,calls,allowed,deniedPermissions:()=>{let value;permission(null,'camera',result=>value=result);return value===false&&permissionCheck()===false;}};
}
test('impresión carga en sesión aislada y conserva A4 horizontal',async()=>{
 const h=harness();assert.deepEqual(await h.print('<style>@page{size:A4 landscape}</style><h1>Reporte</h1>'),{ok:true});
 const w=h.windows[0];assert.equal(w.options.webPreferences.session,h.printSession);assert.equal(w.options.webPreferences.javascript,false);assert.equal(w.options.webPreferences.sandbox,true);assert.equal(w.options.webPreferences.nodeIntegration,false);
 assert.equal(h.calls[0].landscape,true);assert.equal(h.calls[0].silent,false);assert.equal(h.deniedPermissions(),true);assert.equal(w.open().action,'deny');assert.equal(w.closed,true);assert.equal(h.documents.size,0);
});
test('bloquea red, archivos, subrecursos y documentos de otras ventanas',async()=>{
 const h=harness();await h.print('<h1>Reporte</h1>');const id=h.windows[0].id,url=h.windows[0].url;assert.equal(h.windows[0].blockedDuringLoad,true);
 for(const details of [{webContentsId:id,url:'https://example.com/',resourceType:'mainFrame'},{webContentsId:id,url:'file:///secret',resourceType:'mainFrame'},{webContentsId:id,url,resourceType:'script'},{webContentsId:999,url,resourceType:'mainFrame'},{webContentsId:id,url,resourceType:'mainFrame'}])assert.equal(h.allowed(details),false);
});
test('cancelación y fallos cierran la ventana y revocan el documento',async()=>{
 const cancelled=harness('cancel');assert.deepEqual(await cancelled.print('<h1>Reporte</h1>'),{ok:false,cancelled:true});assert.equal(cancelled.windows[0].closed,true);
 for(const mode of ['failure','load-error']) {const h=harness(mode);await assert.rejects(h.print('<h1>private-report-content</h1>'),error=>!error.message.includes('private-report-content'));assert.equal(h.windows[0].closed,true);assert.equal(h.documents.size,0);}
});
test('rechaza documentos vacíos o demasiado grandes antes de abrir ventanas',async()=>{
 const h=harness();for(const value of ['',null,' '.repeat(10),'a'.repeat(8*1024*1024+1)])await assert.rejects(h.print(value));assert.equal(h.windows.length,0);
});
test('dos impresiones simultáneas mantienen sus permisos separados',async()=>{
 const h=harness();assert.deepEqual(await Promise.all([h.print('<h1>Uno</h1>'),h.print('<h1>Dos</h1>')]),[{ok:true},{ok:true}]);assert.equal(h.documents.size,0);assert.equal(h.windows.every(w=>w.closed),true);
});
