const {app,BrowserWindow}=require('electron');const fs=require('node:fs');const path=require('node:path');
app.setPath('userData',path.join(require('node:os').tmpdir(),'futuro-selector-check-'+Date.now()));
const timeout=setTimeout(()=>app.exit(1),30000);
let win;
app.whenReady().then(async()=>{
 win=new BrowserWindow({show:false,width:800,height:600,webPreferences:{offscreen:true,backgroundThrottling:false,contextIsolation:true,nodeIntegration:false}});
 await win.loadFile(path.join(__dirname,'vista-prueba.html'));
 const result=await win.webContents.executeJavaScript(`(()=>{
 window.FuturoApp.enhance(document);
 const input=document.getElementById('chofer-chip-editor');input.focus();input.value='f';input.dispatchEvent(new Event('input',{bubbles:true}));
 const menu=input.closest('.app-combo').querySelector('.app-combo-list');
 const close=document.querySelector('.value-chip button');
 return {options:menu.children.length,expanded:input.getAttribute('aria-expanded'),background:getComputedStyle(close).backgroundColor,nativeList:input.hasAttribute('list')};
 })()`);
 fs.writeFileSync(path.join(__dirname,'verificacion-visual.json'),JSON.stringify(result,null,2));

 const accepted=await win.webContents.executeJavaScript(`(()=>{const input=document.getElementById('chofer-chip-editor');input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));return JSON.parse(document.getElementById('chofer').value)[0];})()`);
 if(result.options!==2||result.expanded!=='true'||result.background!=='rgba(0, 0, 0, 0)'||result.nativeList||accepted!=='Fernando P.')throw Error('Fallo del selector');
 result.accepted=accepted;
 fs.writeFileSync(path.join(__dirname,'verificacion-visual.json'),JSON.stringify(result,null,2));
 await win.webContents.executeJavaScript(`(()=>{const input=document.getElementById('chofer-chip-editor');input.hidden=false;input.focus();input.value='f';input.dispatchEvent(new Event('input',{bubbles:true}));})()`);
 // La captura gráfica no está disponible en este entorno (UnknownVizError).
 // Las comprobaciones usan el DOM y los estilos calculados del Chromium real.
 clearTimeout(timeout);console.log('Selector real: 2 opciones, fondo transparente, Enter guarda nombre completo.');app.quit();
}).catch(error=>{fs.writeFileSync(path.join(__dirname,'error-visual.txt'),error.stack);console.error(error.message);app.exit(1);});
