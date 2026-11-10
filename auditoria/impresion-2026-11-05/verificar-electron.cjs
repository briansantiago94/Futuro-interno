const {app,BrowserWindow,session}=require('electron');const fs=require('node:fs'),path=require('node:path');
app.setPath('userData',path.join(require('node:os').tmpdir(),'futuro-print-test-'+Date.now()));
const timer=setTimeout(()=>app.exit(1),30000);
app.whenReady().then(async()=>{
 session.defaultSession.webRequest.onBeforeRequest((details,callback)=>callback({cancel:!details.url.startsWith('futuro://')}));
 const source=fs.readFileSync(path.resolve(__dirname,'../../desktop/electron/main.js'),'utf8');
 const fn=source.slice(source.indexOf('async function printHtmlDocument('),source.indexOf('\nfunction registerHandlers()',source.indexOf('async function printHtmlDocument(')));
 const windows=[];let printCalls=0;
 class Window {constructor(options){const win=new BrowserWindow({...options,webPreferences:{...options.webPreferences,backgroundThrottling:false}});windows.push(win);win.webContents.print=(options,callback)=>{printCalls++;callback(true);};return win;}}
 const documents=new Map();
 const print=new Function('BrowserWindow','session','mainWindow','printDocuments','crypto',fn+';return printHtmlDocument;')(Window,session,null,documents,require('node:crypto'));
 try {await print('<!doctype html><html><head><style>@page{size:A4 landscape}</style></head><body><h1>Reporte ficticio</h1></body></html>');await Promise.all(windows.filter(win=>!win.isDestroyed()).map(win=>new Promise(resolve=>win.once('closed',resolve))));fs.writeFileSync(path.join(__dirname,'resultado.json'),JSON.stringify({passed:printCalls===1,printCalls,closed:windows.every(win=>win.isDestroyed()),documentsLeft:documents.size},null,2));console.log('Carga de impresión aprobada sin enviar trabajos a una impresora.');}
 catch(error){fs.writeFileSync(path.join(__dirname,'resultado.json'),JSON.stringify({passed:false,error:error.message.split('data:')[0]},null,2));console.log('Fallo reproducido:',error.code||error.message.split('data:')[0]);process.exitCode=1;}
 clearTimeout(timer);app.exit(process.exitCode||0);
}).catch(error=>{fs.writeFileSync(path.join(__dirname,'error.txt'),error.stack);app.exit(1);});
