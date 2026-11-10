(() => {
    document.addEventListener("click", async (event) => {
        const button = event.target.closest("#history-load-more");
        if (!button || button.disabled) return;
        const results = button.closest("#full-history-results");
        const status = results.querySelector("#history-load-status");
        button.disabled = true;
        status.textContent = "Cargando…";
        const url = new URL(window.location.href);
        url.searchParams.set("cursor", button.dataset.cursor);
        url.searchParams.set("fragment", "1");
        url.searchParams.delete("pagina");
        try {
            const response = await fetch(url, {headers: {Accept: "application/json"}});
            if (!response.ok) throw new Error("Error al cargar");
            const data = await response.json();
            if (!button.isConnected) return;
            const fragment = document.createElement("template");
            fragment.innerHTML = data.html;
            results.querySelector("tbody").append(...fragment.content.querySelectorAll("tbody > tr"));
            const count = document.getElementById("history-loaded-count");
            count.textContent = Number(count.textContent) + data.count;
            button.dataset.cursor = data.next_cursor;
            button.hidden = !data.has_more;
            status.textContent = data.has_more ? "" : "No hay más registros.";
        } catch (error) {
            if (button.isConnected) status.textContent = "No se pudo cargar el historial. Volvé a intentarlo.";
        } finally {
            button.disabled = false;
        }
    });
})();
