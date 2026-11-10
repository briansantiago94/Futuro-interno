(() => {
    const data = document.getElementById('user-permission-routes');
    const routes = data && JSON.parse(data.textContent);
    if (!routes) return;
    const rules = routes.map(rule => ({ ...rule, regex: new RegExp(rule.pattern.replace(/\(\?P<[^>]+>/g, '(').replace(/\\Z/g, '$')) }));
    const permitted = (href, method) => {
        const url = new URL(href, location.href);
        if (url.origin !== location.origin) return true;
        const rule = rules.find(item => item.regex.test(url.pathname.replace(/^\//, '')));
        return !rule || rule[method];
    };
    // Grupos de navegación y menús de acciones sin ninguna opción permitida no se muestran.
    const actionable = 'a[href], button:not([type="button"]), input[type="submit"]';
    const hideEmpty = (root) => {
        const containers = [...(root.matches?.('[data-hide-if-empty], .row-menu') ? [root] : []), ...root.querySelectorAll('[data-hide-if-empty], .row-menu')];
        containers.forEach(container => {
            const content = container.matches('.row-menu') ? (container._floatingPanel || container.querySelector('.row-menu-panel')) : container;
            if (!content) return;
            if (![...content.querySelectorAll(actionable)].some(node => !node.closest('[hidden]'))) container.hidden = true;
        });
    };
    const refresh = (root) => {
        const nodes = (selector) => [...(root.matches?.(selector) ? [root] : []), ...root.querySelectorAll(selector)];
        nodes('a[href]').forEach(link => {
            if (!permitted(link.href, 'get')) link.hidden = true;
        });
        nodes('form').forEach(form => {
            if (!permitted(form.action, form.method.toLowerCase())) form.hidden = true;
        });
        hideEmpty(root);
    };
    refresh(document);
    // Sólo se revisan los elementos agregados; los textos que cambian (como el reloj) no disparan recorridos.
    new MutationObserver(mutations => mutations.forEach(mutation => mutation.addedNodes.forEach(node => {
        if (node.nodeType === Node.ELEMENT_NODE && !node.closest('[data-live-clock]')) refresh(node);
    }))).observe(document.body, { childList: true, subtree: true });
})();
