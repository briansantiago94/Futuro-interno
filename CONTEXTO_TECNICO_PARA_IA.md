# Contexto vigente

Código madre: `F:\Futuro interno - Claudio Mejorado\Futuro interno`.

La versión 1.3.0 usa una instalación global en Program Files y datos compartidos en ProgramData para cuentas de Windows de la misma PC. La interfaz usa el protocolo interno de Electron y un motor Django por stdin/stdout. No abre puertos.

Consultar `README.md` y `INSTALACION_COMPARTIDA.md` para rutas, migración, pruebas y reversión. Conservar las migraciones y columnas históricas: las bases instaladas dependen de ellas.

Desarrollar y probar exclusivamente con FUTURO_DATA_DIR temporal. Nunca usar la base operativa para pruebas. No publicar ni configurar servicios externos.
