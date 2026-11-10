## controls.js

```javascript
        const toggle = button("", "combo-toggle");
        toggle.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6"/></svg>';
        toggle.setAttribute("aria-label", "Mostrar opciones");

        root.querySelectorAll("[data-step-km]").forEach((control) => {
            if (control.dataset.stepIconReady) return;
            control.dataset.stepIconReady = "1";
            control.innerHTML = Number(control.dataset.stepKm) > 0
                ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M5 12h14"/><path d="M12 5v14"/></svg>'
                : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M5 12h14"/></svg>';
        });
```

## app.js

```javascript
            const add = document.createElement("button"); add.type = "button";
            add.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M5 12h14"/><path d="M12 5v14"/></svg>';
            add.className = "chips-add-button";
            add.setAttribute("aria-label", `Agregar ${label}`);
```
