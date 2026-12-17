/* Huella del equipo en el navegador.

   El navegador no deja leer el número de hardware de la PC; esto usa lo que sí expone del
   equipo: modelo de la placa de video, núcleos, memoria, pantalla y zona horaria. Se cifra con
   SHA-256 antes de salir del equipo.

   - En cada página la guarda en una cookie para que el servidor registre el equipo.
   - En la pantalla de ingreso de un equipo de confianza la calcula EN EL MOMENTO y la manda con
     el pedido de ingreso: una cookie copiada a otra PC no alcanza, porque la huella de esa otra
     PC no coincide. */
(() => {
    "use strict";

    const gpu = () => {
        try {
            const canvas = document.createElement("canvas");
            const gl = canvas.getContext("webgl") || canvas.getContext("experimental-webgl");
            if (!gl) return "";
            const info = gl.getExtension("WEBGL_debug_renderer_info");
            return info ? `${gl.getParameter(info.UNMASKED_VENDOR_WEBGL)}|${gl.getParameter(info.UNMASKED_RENDERER_WEBGL)}` : "";
        } catch {
            return "";
        }
    };

    const traits = () => {
        const screenSize = [screen.width, screen.height].sort((a, b) => b - a).join("x");
        return [
            "futuro-huella-1",
            gpu(),
            navigator.hardwareConcurrency || "",
            navigator.deviceMemory || "",
            screenSize,
            screen.colorDepth || "",
            Intl.DateTimeFormat().resolvedOptions().timeZone || "",
            navigator.userAgentData?.platform || navigator.platform || "",
        ].join("~");
    };

    const fingerprint = async () => {
        if (!window.crypto?.subtle) return "";
        const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(traits()));
        return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
    };

    fingerprint().then((value) => {
        if (!value) return;
        const secure = location.protocol === "https:" ? "; Secure" : "";
        document.cookie = `futuro_huella=${value}; Path=/; Max-Age=34560000; SameSite=Lax${secure}`;
        // Pantalla de ingreso de un equipo de confianza: entra solo con la huella recién calculada.
        const auto = document.querySelector("form[data-device-auto]");
        if (auto) {
            auto.querySelector('input[name="huella"]').value = value;
            auto.submit();
        }
        const button = document.querySelector("form[data-device-login] input[name='huella']");
        if (button) button.value = value;
    }).catch(() => { /* sin huella: el equipo no puede ser de confianza en el navegador */ });
})();
