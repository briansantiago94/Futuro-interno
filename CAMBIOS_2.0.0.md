# Escritorio 2.0.0: una sola base con la web

La app de escritorio ahora abre la web publicada dentro de su propia ventana.
PC, navegador y teléfono trabajan sobre la misma base: lo que se carga en uno
aparece en los otros.

- **Sin internet:** Portería sin conexión funciona también en la app. Se
  registran salidas y entradas, y se envían solas cuando vuelve la conexión.
  La primera vez hay que abrir la app con internet e iniciar sesión, para que
  el equipo guarde Portería y sus datos.
- **Primer arranque sin internet:** la ventana muestra un aviso y vuelve a
  intentar sola cada 15 segundos.
- **Ventana, impresión y descargas:** se mantienen la barra propia de Windows,
  la impresión de reportes y la descarga de exportaciones.
- **Otros sitios:** los enlaces externos se abren en el navegador. Por ejemplo,
  la verificación de Google para respaldos e importaciones; esas tareas del
  propietario se hacen desde el navegador.
- **Datos anteriores:** el instalador ya no trae motor local ni base. La base
  de la versión 1.x (`C:\ProgramData\FuturoConstrucciones`) no se borra ni se
  modifica. Si quedó algo cargado solo ahí, se sube desde Configuración →
  "Importar un respaldo".
- **Instalación:** se actualiza encima de la versión anterior, en
  `C:\Program Files\FuturoConstrucciones`. El instalador se descarga del flujo
  **Escritorio Windows** de GitHub Actions (artefacto
  *Futuro-Construcciones-Escritorio*).
