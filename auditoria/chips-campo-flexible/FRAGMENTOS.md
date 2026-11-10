```javascript
            const wrapper = document.createElement("span"); wrapper.className = "chips-field-wrapper";
            const box = document.createElement("span"); box.className = "chips-control";
            const list = document.createElement("span"); list.className = "chips-list";
            const row = document.createElement("span"); row.className = "chips-entry";
            const editor = document.createElement("input"); editor.type = "text";
            editor.id = `${source.id}-chip-editor`; editor.autocomplete = "off";
            const label = source.closest("label")?.querySelector("span")?.textContent || source.name;
            editor.setAttribute("aria-label", `Agregar ${label}`);
            const required = source.required; source.required = false; source.hidden = true;
            editor.maxLength = remits ? 80 : 160;
            const add = document.createElement("button"); add.type = "button"; add.textContent = "+";
            add.className = "chips-add-button";
            add.setAttribute("aria-label", `Agregar ${label}`);
            const message = document.createElement("span"); message.className = "chips-message"; message.setAttribute("aria-live", "polite");
            source.after(wrapper); wrapper.append(box, add, message); box.append(list, row); row.append(editor);
```

```css
.chips-field-wrapper { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 8px; min-width: 0; }
.chips-control {
    display: flex; flex: 1 1 0; flex-wrap: wrap; align-items: center; gap: 6px;
    min-width: 0; min-height: var(--control-h); padding: 6px 10px;
    background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--radius-sm);
}
.chips-control:focus-within { border-color: var(--focus); box-shadow: var(--ring); }
.chips-list { display: contents; }
.value-chip { display: inline-flex; align-items: center; gap: .4rem; padding: .25rem .6rem; border: 1px solid #a8bbc7; border-radius: 1rem; background: #edf3f7; color: #183245; max-width: 100%; }
.value-chip span { overflow-wrap: anywhere; }
.chips-add-button {
    display: inline-flex; align-items: center; justify-content: center; flex: 0 0 var(--control-h);
    width: var(--control-h); height: var(--control-h); padding: 0;
    border: 1px solid var(--line-button); border-radius: var(--radius-sm);
    background: var(--surface); color: var(--ink); font-size: 20px; line-height: 1; cursor: pointer;
}
.chips-add-button:hover { background: var(--surface-hover); border-color: var(--brand-strong); }
.chips-add-button:disabled { opacity: .5; cursor: not-allowed; }
.chips-entry { display: flex; flex: 1 1 120px; align-items: center; min-width: 0; }
.chips-entry:has(input[hidden]) { display: none; }
.chips-control .chips-entry input {
    flex: 1; width: 100%; min-width: 0; min-height: 24px; height: auto; padding: 0;
    border: 0; border-radius: 0; background: transparent; box-shadow: none;
}
.chips-control .chips-entry input:focus { outline: none; box-shadow: none; }
.chips-control .chips-entry .app-combo > input { padding-right: 30px; }
.chips-control .combo-toggle { display: flex; align-items: center; justify-content: center; width: 26px; height: 24px; top: 0; right: 0; bottom: auto; padding: 0; line-height: 1; }
.chips-field-wrapper > .chips-message { flex: 1 0 100%; }
.chips-field-wrapper > .chips-message:empty { display: none; }
.chips-entry input[hidden] { display: none; }
.chips-message { color: #9c2929; font-size: .9rem; }
[data-chips][hidden] { display: none; }

.chips-entry .app-combo { flex: 1; min-width: 0; }
.chips-entry .app-combo:has(input[hidden]) { display: none; }

```
