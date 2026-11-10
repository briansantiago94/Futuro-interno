/* Descarga local: filtros actuales, una generación por botón y recuperación ante errores. */
(() => {
    const doc = document;
    const icon = (kind) => {
        const svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('aria-hidden','true');
        const path = doc.createElementNS('http://www.w3.org/2000/svg','path');
        path.setAttribute('d',kind==='pdf'?'M6 3h8l4 4v14H6z M14 3v5h4 M8 16h8 M8 12h5':kind==='search'?'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14 M15 15l6 6':kind==='clear'?'M6 6l12 12 M18 6L6 18':'M4 3h16v18H4z M4 9h16 M4 15h16 M10 9v12');
        svg.append(path); return svg;
    };
    const format = control => control.closest('form')?.querySelector('[data-export-format]')?.value || 'xlsx';
    const enhance = () => {
        doc.querySelectorAll('[data-export-link]').forEach(control => {
            if(control.dataset.exportBusy) return;
            const kind=format(control);control.dataset.exportKind=kind;
            control.querySelector('[data-export-icon]')?.remove();
            const svg=icon(kind);svg.dataset.exportIcon='';control.prepend(svg);
            const label=control.querySelector('[data-export-label]');
            if(label)label.textContent='Exportar '+({xlsx:'Excel',pdf:'PDF',docx:'Word'}[kind]||'archivo');
        });
        doc.querySelectorAll('.filters button[type="submit"], .filter-form button[type="submit"], .filters a.button').forEach(control=>{
            if(control.querySelector('svg') || control.matches('[data-export-link]'))return;
            const label=control.textContent.trim();
            if(!['Buscar','Filtrar','Limpiar'].includes(label))return;
            const svg=icon(label==='Limpiar'?'clear':'search');svg.classList.add('action-glyph');control.prepend(svg);
        });
    };
    const download = async control => {
        if(control.dataset.exportBusy) return;
        const form=control.closest('form');
        const url=new URL(control.getAttribute('href') || control.getAttribute('formaction') || form?.action || window.location.href, window.location.href);
        if(form)url.search=new URLSearchParams(new FormData(form)).toString();
        const label=control.querySelector('[data-export-label]');
        const original=label?.textContent;
        const disabled=control.disabled;
        const previousAria=control.getAttribute('aria-disabled');
        control.dataset.exportBusy='1';control.setAttribute('aria-disabled','true');control.setAttribute('aria-busy','true');
        if(control.tagName==='BUTTON')control.disabled=true;
        control.classList.add('is-generating');if(label)label.textContent='Generando…';
        try {
            const response=await fetch(url.href,{credentials:'same-origin',headers:{'X-Requested-With':'XMLHttpRequest'}});
            if(!response.ok || (response.headers.get('content-type')||'').includes('text/html'))throw new Error('export');
            const blob=await response.blob();
            const header=response.headers.get('content-disposition')||'';
            const encoded=header.match(/filename\*=UTF-8''([^;]+)/i);
            const plain=header.match(/filename="([^"]+)"/i);
            const name=encoded?decodeURIComponent(encoded[1]):plain?.[1]||('Reporte.'+format(control));
            const object=URL.createObjectURL(blob);
            try {
                const link=doc.createElement('a');link.href=object;link.download=name;doc.body.append(link);link.click();link.remove();
            } finally {window.setTimeout(()=>URL.revokeObjectURL(object),60000);}
        } catch(error) {
            window.FuturoApp?.showFeedback('No se pudo generar el archivo. Volvé a intentarlo.',{tone:'error'});
        } finally {
            delete control.dataset.exportBusy;control.disabled=disabled;
            control.removeAttribute('aria-busy');
            if(previousAria===null)control.removeAttribute('aria-disabled');else control.setAttribute('aria-disabled',previousAria);
            control.classList.remove('is-generating');if(label)label.textContent=original;
            if(control.isConnected)enhance();
        }
    };
    doc.addEventListener('click', event => {
        const control=event.target.closest?.('[data-export-link]');
        if(!control || event.button!==0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)return;
        event.preventDefault();event.stopImmediatePropagation();void download(control);
    }, true);
    doc.addEventListener('submit', event => {
        const control=event.submitter;
        if(!control?.matches('[data-export-link]'))return;
        event.preventDefault();event.stopImmediatePropagation();void download(control);
    }, true);
    doc.addEventListener('change',event=>{if(event.target.matches('[data-export-format]'))enhance();});
    doc.addEventListener('app:content-updated',enhance);
    enhance();
})();
