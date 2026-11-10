## app.js — contador y actualización

```javascript
    const updateElapsedTimes = (root = doc) => {
        const now = (window.FuturoControls?.time?.now() || new Date()).getTime();
        root.querySelectorAll("[data-elapsed-since]").forEach((node) => {
            const started = Date.parse(node.dataset.elapsedSince);
            if (!Number.isFinite(started)) return;
            const minutes = Math.max(0, Math.floor((now - started) / 60000));
            let text = "Hace menos de un minuto";
            if (minutes > 0) {
                const days = Math.floor(minutes / 1440);
                const hours = Math.floor(minutes / 60) % 24;
                const remainder = minutes % 60;
                const parts = [];
                if (days) parts.push(`${days} día${days === 1 ? "" : "s"}`);
                if (hours) parts.push(`${hours} hora${hours === 1 ? "" : "s"}`);
                if (remainder && parts.length < 2) parts.push(`${remainder} minuto${remainder === 1 ? "" : "s"}`);
                text = `Hace ${parts.join(", ")}`;
            }
            if (node.textContent !== text) node.textContent = text;
        });
    };
    window.setInterval(() => updateElapsedTimes(), 60000);
    doc.addEventListener("visibilitychange", () => { if (!doc.hidden) updateElapsedTimes(); });
    window.addEventListener("pageshow", () => updateElapsedTimes());

```

En enhance(root), antes de inicializar los componentes:

```javascript
updateElapsedTimes(root);
```

## index.html — salida del viaje

```html
<span class="cell-subtext" data-elapsed-since="{{ movement.departure_at|date:'c' }}">Hace {{ movement.departure_at|timesince }}</span>
```

Se conservan el tema persistente, la sincronización de iframes, el campo flexible y los SVG de los pasos anteriores. 30 pruebas JavaScript y 16 Django aprobadas. Datos de captura ficticios y base operativa sin modificaciones.
