// electron-builder lo ejecuta al terminar de armar la app (afterPack), antes del instalador.
// Desde la versión 2 la app muestra la web publicada: no lleva motor local, base ni semilla.
const fs = require('node:fs');
const path = require('node:path');

function fail(message) {
  throw new Error(`Verificación del paquete: ${message}`);
}

exports.default = async function verifyPackagedAssets(context) {
  const platform = context.electronPlatformName === 'mas' ? 'darwin' : context.electronPlatformName;
  const resources = platform === 'darwin'
    ? path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`, 'Contents', 'Resources')
    : path.join(context.appOutDir, 'resources');
  for (const stale of ['backend', 'seed']) {
    if (fs.existsSync(path.join(resources, stale))) fail(`sobra ${stale}: la app ya no usa una base local.`);
  }
  const app = path.join(resources, 'app.asar');
  if (!fs.existsSync(app)) fail('falta app.asar.');
  const asar = require('@electron/asar');
  const files = new Set(asar.listPackage(app).map((file) => file.replaceAll('\\', '/')));
  for (const file of ['/electron/main.js', '/electron/preload.js', '/electron/sin-conexion.html', '/electron/sin-conexion.js', '/electron/icono.png']) {
    if (!files.has(file)) fail(`falta ${file} en el paquete.`);
  }
  process.stdout.write('  • paquete verificado: ventana de la web con aviso sin conexión\n');
};
