/* Calendario offline. El input date conserva nombre, validación y eventos originales. */
(() => {
    const doc = document;
    const months = ['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'];
    const pad = value => String(value).padStart(2,'0');
    const makeDate = (year,month,day) => { const date=new Date(0);date.setFullYear(year,month,day);date.setHours(12,0,0,0);return date; };
    const iso = date => `${String(date.getFullYear()).padStart(4,'0')}-${pad(date.getMonth()+1)}-${pad(date.getDate())}`;
    const parse = value => {
        if(!/^\d{4}-\d{2}-\d{2}$/.test(value||''))return null;
        const [year,month,day]=value.split('-').map(Number);const date=makeDate(year,month-1,day);
        return year>=1 && year<=9999 && iso(date)===value?date:null;
    };
    const today = () => parse(window.FuturoControls?.time?.parts().date) || makeDate(new Date().getFullYear(),new Date().getMonth(),new Date().getDate());
    const allowed = (input,date) => date.getFullYear()>=1 && date.getFullYear()<=9999 && (!parse(input.min)||iso(date)>=input.min) && (!parse(input.max)||iso(date)<=input.max);
    const node = (tag,css,text) => {const el=doc.createElement(tag);if(css)el.className=css;if(text!==undefined)el.textContent=text;return el;};
    const button = (text,label) => {const el=node('button','',text);el.type='button';el.setAttribute('form','futuro-calendar-controls');if(label)el.setAttribute('aria-label',label);return el;};
    let current = null, sequence = 0;
    const states = new Set();
    const close = (restore=false) => {
        if(!current)return;
        const state=current;current=null;
        if(state.popup.matches(':popover-open'))state.popup.hidePopover();
        state.trigger.setAttribute('aria-expanded','false');
        if(restore && state.trigger.isConnected)state.trigger.focus();
    };
    const position = state => {
        const box=state.trigger.getBoundingClientRect();const panel=state.popup.getBoundingClientRect();
        state.popup.style.left=Math.max(8,Math.min(box.left,window.innerWidth-panel.width-8))+'px';
        state.popup.style.top=Math.max(8,Math.min(box.bottom+6,window.innerHeight-panel.height-8))+'px';
    };
    const setup = input => {
        if(input.dataset.dateReady || input.type!=='date')return;
        input.dataset.dateReady='1';input.setAttribute('data-date-source','');input.hidden=true;input.setAttribute('aria-hidden','true');
        const label=input.closest('label')?.querySelector('span')?.textContent || input.closest('label')?.textContent.trim() || input.getAttribute('aria-label') || input.name || 'Fecha';
        const labels=[...input.labels||[]];
        const wrapper=node('span','date-control');input.before(wrapper);
        const trigger=button('','Elegir '+label);trigger.className='date-trigger';trigger.removeAttribute('form');
        trigger.id=`date-picker-${++sequence}`;trigger.setAttribute('aria-haspopup','dialog');trigger.setAttribute('aria-expanded','false');
        const popup=node('div','date-popover');popup.id=trigger.id+'-panel';popup.setAttribute('popover','manual');popup.setAttribute('role','dialog');popup.setAttribute('aria-label','Calendario: '+label);
        trigger.setAttribute('aria-controls',popup.id);input.tabIndex=-1;
        labels.forEach(item=>{item.htmlFor=trigger.id;});
        wrapper.append(input,trigger);
        (input.closest('dialog') || doc.body).append(popup);
        const state={input,trigger,popup,year:0,month:0};
        states.add(state);
        const sync = () => { const date=parse(input.value);trigger.textContent=date?`${pad(date.getDate())}/${pad(date.getMonth()+1)}/${date.getFullYear()}`:'DD/MM/AAAA';trigger.disabled=input.disabled||input.readOnly;trigger.setAttribute('aria-required',String(input.required));trigger.removeAttribute('aria-invalid'); };
        const commit = value => {
            input.value=value;sync();close(true);
            input.dispatchEvent(new Event('input',{bubbles:true}));
            input.dispatchEvent(new Event('change',{bubbles:true}));
        };
        const focusDate = date => {
            if(!allowed(input,date))return;
            state.year=date.getFullYear();state.month=date.getMonth();render();
            popup.querySelector(`[data-date="${iso(date)}"]`)?.focus();
        };
        const render = () => {
            popup.replaceChildren();
            const header=node('div','date-calendar-header');
            const previous=button('‹','Mes anterior');const next=button('›','Mes siguiente');
            const month=node('select');month.setAttribute('aria-label','Mes');month.setAttribute('form','futuro-calendar-controls');
            months.forEach((name,index)=>{const option=node('option','',name);option.value=String(index);month.append(option);});month.value=String(state.month);
            const year=node('input');year.type='number';year.min='1';year.max='9999';year.value=String(state.year);year.setAttribute('aria-label','Año');year.setAttribute('form','futuro-calendar-controls');
            const move = delta => {const d=makeDate(state.year,state.month+delta,1);if(d.getFullYear()<1 || d.getFullYear()>9999)return;state.year=d.getFullYear();state.month=d.getMonth();render();};
            previous.disabled=state.year===1&&state.month===0;next.disabled=state.year===9999&&state.month===11;
            previous.addEventListener('click',()=>{move(-1);popup.querySelector('[aria-label="Mes anterior"]')?.focus();});next.addEventListener('click',()=>{move(1);popup.querySelector('[aria-label="Mes siguiente"]')?.focus();});
            month.addEventListener('change',()=>{state.month=Number(month.value);render();popup.querySelector('[aria-label="Mes"]')?.focus();});
            const changeYear=()=>{const value=Number(year.value);if(Number.isInteger(value)&&value>=1&&value<=9999){state.year=value;render();popup.querySelector('[aria-label="Año"]')?.focus();}};
            year.addEventListener('change',changeYear);year.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();changeYear();}});
            header.append(previous,month,year,next);popup.append(header);
            const weekdays=node('div','date-weekdays');['L','M','X','J','V','S','D'].forEach(name=>weekdays.append(node('span','',name)));popup.append(weekdays);
            const days=node('div','date-days');days.setAttribute('role','group');days.setAttribute('aria-label','Días del mes');
            const first=makeDate(state.year,state.month,1);const offset=(first.getDay()+6)%7;const count=makeDate(state.year,state.month+1,0).getDate();
            for(let cell=0;cell<42;cell++){
                const number=cell-offset+1;
                if(number<1||number>count){days.append(node('span'));continue;}
                const date=makeDate(state.year,state.month,number);const value=iso(date);const day=button(String(number),`${number} de ${months[state.month]} de ${state.year}`);
                day.tabIndex=(value===(parse(input.value)?input.value:iso(today())) || (number===1 && !(parse(input.value)?input.value:iso(today())).startsWith(`${state.year}-${pad(state.month+1)}-`)))?0:-1;
                day.dataset.date=value;day.disabled=!allowed(input,date);day.setAttribute('aria-selected',String(value===input.value));
                if(value===iso(today()))day.setAttribute('aria-current','date');
                day.addEventListener('pointerdown',event=>{if(event.button===0&&!day.disabled){event.preventDefault();event.stopPropagation();commit(value);}});
                day.addEventListener('click',event=>{if(event.detail===0&&!day.disabled)commit(value);});
                day.addEventListener('keydown',event=>{
                    const delta={ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7}[event.key];
                    if(delta!==undefined){event.preventDefault();const target=makeDate(date.getFullYear(),date.getMonth(),date.getDate()+delta);focusDate(target);}
                });days.append(day);
            }popup.append(days);
            const actions=node('div','date-calendar-actions');const now=button('Hoy');now.disabled=!allowed(input,today());now.addEventListener('click',()=>commit(iso(today())));actions.append(now);
            if(!input.required){const clear=button('Limpiar');clear.addEventListener('click',()=>commit(''));actions.append(clear);}
            const cancel=button('Cerrar');cancel.addEventListener('click',()=>close(true));actions.append(cancel);popup.append(actions);
            if(current===state)position(state);
        };
        const open = () => {
            if(trigger.disabled)return;
            if(current===state){close();return;}
            close();const value=parse(input.value)||today();
            const clamped= parse(input.min)&&iso(value)<input.min?parse(input.min):parse(input.max)&&iso(value)>input.max?parse(input.max):value;
            state.year=clamped.getFullYear();state.month=clamped.getMonth();render();
            current=state;popup.showPopover();trigger.setAttribute('aria-expanded','true');position(state);
            (popup.querySelector('[aria-selected="true"]:not(:disabled)')||popup.querySelector('[data-date]:not(:disabled)')||popup.querySelector('button')).focus();
        };
        trigger.addEventListener('click',event=>{if(!popup.contains(event.target))open();});
        input.addEventListener('click',event=>{event.preventDefault();open();});
        input.addEventListener('change',sync);
        input.addEventListener('invalid',event=>{event.preventDefault();sync();trigger.setAttribute('aria-invalid','true');trigger.focus();if(current!==state)open();});
        popup.addEventListener('focusout',()=>setTimeout(()=>{if(current===state&&!popup.contains(doc.activeElement)&&doc.activeElement!==trigger)close();},15));
        popup.addEventListener('pointerdown',event=>event.stopPropagation());
        popup.addEventListener('click',event=>event.stopPropagation());
        popup.addEventListener('input',event=>event.stopPropagation());popup.addEventListener('change',event=>event.stopPropagation());
        popup.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close(true);}else if(event.key==='Enter'&&event.target.tagName==='INPUT'){event.stopPropagation();}});
        new MutationObserver(sync).observe(input,{attributes:true,attributeFilter:['min','max','disabled','readonly','required','value']});sync();
    };
    const enhance = () => {
        if(current && !current.trigger.isConnected)close();
        states.forEach(state=>{if(!state.input.isConnected){state.popup.remove();states.delete(state);}});
        doc.querySelectorAll('input[type="date"]').forEach(setup);
    };
    doc.addEventListener('pointerdown',event=>{if(current&&!current.popup.contains(event.target)&&!current.trigger.contains(event.target))close();},true);
    doc.addEventListener('keydown',event=>{if(event.key==='Escape'&&current){event.preventDefault();event.stopPropagation();close(true);}},true);
    if(window.parent!==window){
        try{const lifetime=new AbortController();window.parent.document.addEventListener('pointerdown',()=>close(),{capture:true,signal:lifetime.signal});window.addEventListener('pagehide',()=>lifetime.abort(),{once:true});}catch(_error){ /* Otro origen: el calendario sigue siendo local al marco. */ }
    }
    window.addEventListener('resize',()=>close());window.addEventListener('scroll',event=>{if(current&&event.target instanceof Node&&current.popup.contains(event.target))return;close();},true);
    doc.addEventListener('app:content-updated',enhance);
    new MutationObserver(enhance).observe(doc.body,{childList:true,subtree:true});enhance();
})();
