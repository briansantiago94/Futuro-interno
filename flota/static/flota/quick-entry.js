/* Enter conserva la confirmación de burbujas y listas; avanza en campos simples. */
document.addEventListener('keydown', event => {
 const form=event.target.closest('.quick-departure');
 if(!form || event.key!=='Enter' || event.isComposing || event.defaultPrevented) return;
 if(!event.target.matches('input:not([type=hidden])') || event.target.closest('.chips-field-wrapper') || event.target.hasAttribute('data-suggestions')) return;
 const fields=[...form.querySelectorAll('input,select,textarea,button[type=submit]')].filter(el=>!el.disabled && el.getClientRects().length && el.type!=='hidden');
 const next=fields[fields.indexOf(event.target)+1];
 if(next){event.preventDefault();next.focus();}
});
