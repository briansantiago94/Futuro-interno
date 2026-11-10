const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../../flota/static/flota/exports.js'),'utf8');
function setup({fail=false,button=false}={}){
 const events={};let pending, calls=0, downloaded, message;const values=[['driver','Juan'],['worksite','Canning'],['year','2026'],['format','xlsx']];
 const label={textContent:'Exportar Excel'};const attrs={};const classes=new Set();
 const form={action:'futuro://app/exportar/',querySelector:()=>({value:'xlsx'}),values};
 const control={tagName:button?'BUTTON':'A',dataset:{},disabled:false,isConnected:true,closest:()=>form,querySelector:q=>q.includes('label')?label:null,
  getAttribute:name=>name==='href'&&!button?'futuro://app/exportar/':attrs[name]??null,setAttribute:(k,v)=>attrs[k]=v,removeAttribute:k=>delete attrs[k],
  prepend(){},classList:{add:v=>classes.add(v),remove:v=>classes.delete(v)},matches:()=>true};
 const element=()=>({dataset:{},setAttribute(){},append(){},classList:{add(){}},click(){downloaded=this.download;},remove(){}});
 const doc={body:{append(){}},querySelectorAll:q=>q==='[data-export-link]'?[control]:[],createElementNS:element,createElement:element,addEventListener:(type,fn)=>events[type]=fn};
 class LocalURL extends URL{}LocalURL.createObjectURL=()=> 'blob:futuro://app/test';LocalURL.revokeObjectURL=()=>{};
 const context={document:doc,URL:LocalURL,URLSearchParams,FormData:class{constructor(f){this.data=f.values;}[Symbol.iterator](){return this.data[Symbol.iterator]();}},
 window:{location:{href:'futuro://app/listado/'},setTimeout(){},FuturoApp:{showFeedback(text){message=text;}}},
 fetch:async url=>{calls++;pending=url;await new Promise(resolve=>{context.release=resolve;});if(fail)throw Error('fallo');return{ok:true,headers:{get:name=>name==='content-type'?'application/pdf':'attachment; filename="Reporte_Canning_2026.xlsx"'},blob:async()=>({})};}};
 vm.runInNewContext(source,context);
 const click=()=>events.click({target:{closest:()=>control},button:0,preventDefault(){},stopImmediatePropagation(){}});
 return{control,label,click,attrs,get calls(){return calls;},get url(){return pending;},get downloaded(){return downloaded;},get message(){return message;},async finish(){context.release();await new Promise(resolve=>setImmediate(resolve));}};
}
test('exportación bloquea doble clic, conserva filtros, usa nombre del servidor y recupera botón',async()=>{const x=setup();x.click();x.click();assert.equal(x.calls,1);assert.equal(x.attrs['aria-disabled'],'true');assert.equal(x.label.textContent,'Generando…');const url=new URL(x.url);assert.equal(url.searchParams.get('worksite'),'Canning');assert.equal(url.searchParams.get('year'),'2026');await x.finish();assert.equal(x.downloaded,'Reporte_Canning_2026.xlsx');assert.equal(x.attrs['aria-disabled'],undefined);assert.equal(x.label.textContent,'Exportar Excel');});
test('botón de formulario usa la acción de exportación y se habilita ante error',async()=>{const x=setup({button:true,fail:true});x.click();assert.equal(new URL(x.url).pathname,'/exportar/');assert.equal(x.control.disabled,true);await x.finish();assert.equal(x.control.disabled,false);assert.ok(x.message.includes('Volvé a intentarlo'));});
