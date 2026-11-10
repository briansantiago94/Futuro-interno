// Compila el motor Python con PyInstaller para el sistema actual y lo prueba antes de empaquetar.
const { spawn, spawnSync } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { backendSourcesHash, desktopRoot, projectRoot } = require('./backend-sources');

const isWindows = process.platform === 'win32';
const backendDir = path.join(desktopRoot, 'backend');
const runtimeDir = path.join(backendDir, 'runtime');
const version = require(path.join(desktopRoot, 'package.json')).version;

function fail(message) {
  process.stderr.write(`\n${message}\n\n`);
  process.exit(1);
}

function projectPython() {
  if (process.env.FUTURO_PYTHON) return process.env.FUTURO_PYTHON;
  return path.join(projectRoot, '.venv', ...(isWindows ? ['Scripts', 'python.exe'] : ['bin', 'python']));
}

function checkWorker(executable) {
  // Petición real al motor recién compilado, con datos temporales (nunca los del usuario).
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'futuro-motor-'));
  return new Promise((resolve) => {
    const child = spawn(executable, ['--worker'], {
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: {
        ...process.env,
        FUTURO_DATA_DIR: dataDir,
        FUTURO_APP_VERSION: version,
        DJANGO_SETTINGS_MODULE: 'porteria.settings',
        DJANGO_DEBUG: '0',
        DJANGO_ALLOWED_HOSTS: 'app.local',
        DJANGO_SECRET_KEY: crypto.randomBytes(48).toString('base64url'),
        PYTHONIOENCODING: 'utf-8',
      },
    });
    let stdout = '';
    let stderr = '';
    let problem = 'El motor compilado terminó sin responder.';
    const timer = setTimeout(() => {
      problem = 'El motor compilado no respondió a tiempo.';
      child.kill();
    }, 180000);
    child.stderr.on('data', (data) => { stderr = `${stderr}${data}`.slice(-20000); });
    child.stdout.on('data', (data) => {
      stdout += data.toString('utf8');
      let index = stdout.indexOf('\n');
      while (index !== -1) {
        const line = stdout.slice(0, index).trim();
        stdout = stdout.slice(index + 1);
        index = stdout.indexOf('\n');
        if (!line) continue;
        const message = JSON.parse(line);
        if (message.type === 'ready') {
          child.stdin.write(`${JSON.stringify({ id: 1, type: 'request', method: 'GET', path: '/ingresar/', query: '', headers: {}, body: '' })}\n`);
        } else if (message.id === 1) {
          const status = message.ok ? message.result.status : message.error;
          problem = status === 200 ? '' : `El motor compilado respondió ${status} a /ingresar/.`;
          child.stdin.end();
        }
      }
    });
    child.on('error', (error) => { problem = `No se pudo ejecutar el motor compilado: ${error.message}`; });
    child.on('close', () => {
      clearTimeout(timer);
      fs.rmSync(dataDir, { recursive: true, force: true });
      resolve(problem ? `${problem}\n${stderr.trim().slice(-4000)}` : '');
    });
  });
}

async function main() {
  const python = projectPython();
  if (path.isAbsolute(python) && !fs.existsSync(python)) {
    fail(`No se encontró el Python del proyecto (${python}).\nEjecutá "python tareas.py preparar" en la carpeta del proyecto.`);
  }
  const probe = spawnSync(python, ['-c', 'import platform, PyInstaller; print(platform.machine())'], { encoding: 'utf8' });
  if (probe.status !== 0) {
    fail('Falta PyInstaller en el entorno del proyecto.\nInstalalo con "python tareas.py instalador" o con pip install -r requirements-build.txt dentro del .venv.');
  }
  const machine = probe.stdout.trim().toLowerCase();
  const arch = { x86_64: 'x64', amd64: 'x64', arm64: 'arm64', aarch64: 'arm64', i386: 'ia32', i686: 'ia32', x86: 'ia32' }[machine] || machine;

  fs.rmSync(path.join(runtimeDir, 'futuro-backend'), { recursive: true, force: true });
  fs.rmSync(path.join(runtimeDir, 'build-info.json'), { force: true });
  const sources = backendSourcesHash();
  const build = spawnSync(python, [
    '-m', 'PyInstaller', '--noconfirm', '--clean', '--log-level', 'WARN',
    '--distpath', runtimeDir,
    '--workpath', path.join(backendDir, 'build'),
    path.join(backendDir, 'futuro-backend.spec'),
  ], { cwd: backendDir, stdio: 'inherit' });
  if (build.status !== 0) fail('PyInstaller no pudo compilar el motor local.');

  const executable = path.join(runtimeDir, 'futuro-backend', isWindows ? 'futuro-backend.exe' : 'futuro-backend');
  if (!fs.existsSync(executable)) fail(`PyInstaller terminó sin generar ${executable}.`);
  const problem = await checkWorker(executable);
  if (problem) fail(problem);

  fs.writeFileSync(path.join(runtimeDir, 'build-info.json'), `${JSON.stringify({
    platform: process.platform,
    arch,
    version,
    sources,
    builtAt: new Date().toISOString(),
  }, null, 2)}\n`);
  process.stdout.write(`Motor local compilado y probado para ${process.platform}-${arch}: ${executable}\n`);
}

main().catch((error) => fail(error.stack || String(error)));
