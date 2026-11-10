/* Atajos locales: reutilizan acciones visibles y conservan los filtros. */
(() => {
    const doc = document;
    const visible = node => Boolean(node && !node.disabled && !node.closest('[hidden], [inert]') && node.getClientRects().length);
    const editing = node => Boolean(node?.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"]'));
    const search = root => [...root.querySelectorAll('form.filters input, form.filter-form input, .filters form input')]
        .filter(visible).find(node => node.type === 'search' || node.name === 'q') ||
        [...root.querySelectorAll('.filters input[name="remittance"], form.filters input[type="text"], form.filter-form input[type="text"]')].find(visible);
    const initializeKm = () => {
        doc.querySelectorAll('input[data-km-caret="end"]').forEach(input => {
            if (input.dataset.caretReady) return;
            input.dataset.caretReady = '1';
            let pointer = false;
            const end = () => input.setSelectionRange(input.value.length, input.value.length);
            input.addEventListener('pointerdown', () => { pointer = true; });
            input.addEventListener('pointerup', () => { pointer = false; });
            input.addEventListener('pointercancel', () => { pointer = false; });
            input.addEventListener('focus', () => { if (!pointer) end(); });
            if (doc.activeElement === input) end();
            // No se reescribe value ni se mueve el cursor en input/change.
        });
    };
    initializeKm();
    doc.addEventListener('app:content-updated', initializeKm);
    doc.addEventListener('keydown', event => {
        if (event.defaultPrevented || event.isComposing || event.altKey || event.repeat) return;
        const key = event.key.toLowerCase();
        const dialogs = [...doc.querySelectorAll('dialog[open]')];
        const dialog = dialogs[dialogs.length - 1];
        const root = dialog || doc.querySelector('main.page');
        if (!root) return;
        if ((event.ctrlKey || event.metaKey) && key === 'f') {
            const input = search(root);
            if (!input) return;
            event.preventDefault(); input.focus(); input.select(); return;
        }
        if (event.key === 'F2' || ((event.ctrlKey || event.metaKey) && key === 'n')) {
            if (editing(doc.activeElement) || dialog || root.querySelector('form[method="post"]')) return;
            const action = [...root.querySelectorAll('.page-heading a[href], [data-new-record]')].find(link =>
                visible(link) && /\/(nuevo|nueva|nueva-entrada)\//.test(new URL(link.href, window.location.href).pathname));
            if (!action) return;
            event.preventDefault(); action.click(); return;
        }
        if (event.key !== 'Escape') return;
        if (dialog) {
            event.preventDefault();
            if (typeof dialog.requestClose === 'function') dialog.requestClose();
            else if (dialog.dispatchEvent(new Event('cancel', { cancelable: true }))) dialog.close();
            return;
        }
        const input = search(root);
        if (!input?.value || (editing(doc.activeElement) && doc.activeElement !== input)) return;
        event.preventDefault(); input.value = '';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus();
    });
})();
