// electron-builder lo ejecuta al terminar de armar la app (afterPack), antes del instalador:
// comprueba que el motor corresponda al sistema y a las fuentes, y que estáticos y semilla estén completos.
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { Arch } = require('electron-builder');
const { backendSourcesHash, desktopRoot, projectRoot } = require('./backend-sources');

const isJunk = (name) => name.startsWith('.') || name === 'Thumbs.db' || name.includes('.backup_antes_');

function fail(message) {
  throw new Error(`Verificación del paquete: ${message}`);
}

function sha256(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function listFiles(directory, base = directory) {
  if (!fs.existsSync(directory)) return [];
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const file = path.join(directory, entry.name);
    if (entry.isDirectory()) return listFiles(file, base);
    return entry.isFile() ? [path.relative(base, file)] : [];
  });
}

exports.default = async function verifyPackagedAssets(context) {
  const platform = context.electronPlatformName === 'mas' ? 'darwin' : context.electronPlatformName;
  const arch = Arch[context.arch];
  const resources = platform === 'darwin'
    ? path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`, 'Contents', 'Resources')
    : path.join(context.appOutDir, 'resources');

  const infoFile = path.join(desktopRoot, 'backend', 'runtime', 'build-info.json');
  if (!fs.existsSync(infoFile)) fail('falta compilar el motor local (npm run build:backend).');
  const info = JSON.parse(fs.readFileSync(infoFile, 'utf8'));
  if (info.platform !== platform || info.arch !== arch) {
    fail(`el motor local está compilado para ${info.platform}-${info.arch} y el paquete es para ${platform}-${arch}. `
      + 'PyInstaller no hace compilación cruzada: generá cada instalador en su propio sistema.');
  }
  if (info.sources !== backendSourcesHash()) {
    fail('el motor local no coincide con las fuentes actuales de flota/ y porteria/. Ejecutá npm run build:backend (npm run dist ya lo hace).');
  }

  const executableName = platform === 'win32' ? 'futuro-backend.exe' : 'futuro-backend';
  const builtExecutable = path.join(desktopRoot, 'backend', 'runtime', 'futuro-backend', executableName);
  const packagedExecutable = path.join(resources, 'backend', 'runtime', 'futuro-backend', executableName);
  if (!fs.existsSync(packagedExecutable)) fail(`falta ${packagedExecutable}.`);
  if (platform !== 'win32' && !(fs.statSync(packagedExecutable).mode & 0o111)) fail('el motor local empaquetado no tiene permiso de ejecución.');
  if (sha256(builtExecutable) !== sha256(packagedExecutable)) fail('el motor empaquetado no coincide con el compilado.');

  const sourceStatic = path.join(projectRoot, 'flota', 'static', 'flota');
  const packagedStatic = path.join(resources, 'backend', 'app', 'staticfiles', 'flota');
  const expected = listFiles(sourceStatic).filter((file) => !file.split(path.sep).some(isJunk));
  for (const file of expected) {
    const packaged = path.join(packagedStatic, file);
    if (!fs.existsSync(packaged) || sha256(packaged) !== sha256(path.join(sourceStatic, file))) {
      fail(`el estático ${file} empaquetado no coincide con el del proyecto.`);
    }
  }
  const extra = listFiles(packagedStatic).filter((file) => !expected.includes(file));
  if (extra.length) fail(`sobran estáticos en el paquete: ${extra.join(', ')}.`);

  if (!fs.existsSync(path.join(resources, 'seed', 'config', 'settings.json'))) fail('falta la configuración inicial (seed/config/settings.json).');
  const seedDatabase = path.join(desktopRoot, 'seed', 'futuro_construcciones.db');
  if (fs.existsSync(seedDatabase) && !fs.existsSync(path.join(resources, 'seed', 'futuro_construcciones.db'))) {
    fail('falta la base inicial en el paquete.');
  }

  process.stdout.write(`  • paquete verificado: motor ${platform}-${arch}, ${expected.length} estáticos, semilla completa\n`);
};
