(() => {
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input, options = {}) => {
        const method = (options.method || input?.method || 'GET').toUpperCase();
        const previous = options.body?.get?.('_futuro_revision');
        const response = await originalFetch(input, options);
        // Solo el propio guardado confirmado puede actualizar los formularios
        // que compartían su revisión. Un GET externo nunca rejuvenece datos viejos.
        if (previous && !['GET', 'HEAD', 'OPTIONS'].includes(method) && response.ok) {
            const next = response.headers.get('X-Futuro-Revision');
            if (next) {
                document.querySelectorAll('input[name="_futuro_revision"]').forEach((field) => {
                    if (field.value === previous) field.value = next;
                });
            }
        }
        return response;
    };
})();
