(() => {
    const root = window.top || window;
    root.location.replace(root.location.href);
})();
