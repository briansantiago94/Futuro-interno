const { app, BrowserWindow, Menu, protocol, session, ipcMain, dialog } = require('electron');
const { spawn } = require('node:child_process');
const crypto = require('node:crypto');
const { promises: fs } = require('node:fs');
const path = require('node:path');

const scheme = 'futuro';
const isDevelopment = !app.isPackaged;
const isWindows = process.platform === 'win32';
const isMac = process.platform === 'darwin';
const smokeTestFile = process.env.FUTURO_SMOKE_TEST ? path.resolve(process.env.FUTURO_SMOKE_TEST) : '';
const desktopRoot = path.resolve(__dirname, '..');
const STARTUP_TIMEOUT_MS = 3 * 60 * 1000;
const REQUEST_TIMEOUT_MS = 5 * 60 * 1000;
// Es la carpeta que ya usan las instalaciones de Windows: cambiarla haría arrancar con la base vacía.
const DATA_FOLDER = 'futuro-construcciones-desktop';
const PRODUCT_ID = 'ar.com.futuroconstrucciones.gestion';
const sharedInstallation = isWindows && !isDevelopment && !smokeTestFile;
if (isWindows) app.setAppUserModelId(PRODUCT_ID);

let mainWindow;
let backendProcess = null;
let backendReadyPromise = null;
let backendReady = false;
let backendStderr = '';
let nextBackendRequestId = 1;
let isQuitting = false;
let shutdownStarted = false;
let smokeTestFinished = false;
let changeTimer = null;
let pollingChanges = false;
let restoringData = false;
let lastRevision = null;
let secretKey = '';
const pendingBackendRequests = new Map();
const activeWrites = new Map();
// Documentos permitidos únicamente en la sesión aislada de impresión.
const printDocuments = new Map();

// Los datos de desarrollo quedan separados de los de la app instalada.
if (process.env.FUTURO_USER_DATA_DIR) {
  app.setPath('userData', path.resolve(process.env.FUTURO_USER_DATA_DIR));
} else {
  app.setPath('userData', path.join(app.getPath('appData'), isDevelopment ? `${DATA_FOLDER}-desarrollo` : DATA_FOLDER));
}

protocol.registerSchemesAsPrivileged([
  {
    scheme,
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      corsEnabled: false,
      stream: true,
    },
  },
]);

function projectRoot() {
  return path.resolve(desktopRoot, '..');
}

function seedRoot() {
  return isDevelopment ? path.join(desktopRoot, 'seed') : path.join(process.resourcesPath, 'seed');
}

function staticRoot() {
  // En desarrollo se sirven las fuentes directamente, sin collectstatic.
  return isDevelopment
    ? path.join(projectRoot(), 'flota', 'static')
    : path.join(process.resourcesPath, 'backend', 'app', 'staticfiles');
}

function backendCommand() {
  if (!isDevelopment) {
    const name = isWindows ? 'futuro-backend.exe' : 'futuro-backend';
    return { executable: path.join(process.resourcesPath, 'backend', 'runtime', 'futuro-backend', name), args: ['--worker'] };
  }
  const venvPython = isWindows ? ['Scripts', 'python.exe'] : ['bin', 'python'];
  return {
    executable: process.env.FUTURO_PYTHON || path.join(projectRoot(), '.venv', ...venvPython),
    args: [path.join(desktopRoot, 'backend', 'desktop_wsgi.py'), '--worker'],
  };
}

function runtimePaths() {
  const data = sharedInstallation
    ? path.join(process.env.ProgramData || 'C:\\ProgramData', 'FuturoConstrucciones')
    : path.resolve(process.env.FUTURO_DATA_DIR || app.getPath('userData'));
  return {
    data,
    config: path.join(data, 'config'),
    logs: path.join(data, 'logs'),
    backups: path.join(data, 'backups'),
    media: path.join(data, 'media'),
  };
}

function exists(file) {
  return fs.stat(file).then(() => true, () => false);
}

async function writeLog(level, message, error) {
  const detail = error ? ` ${error.stack || error.message || error}` : '';
  const line = `${new Date().toISOString()} ${level} ${message}${detail}\n`;
  if (smokeTestFile) process.stdout.write(line);
  try {
    const paths = runtimePaths();
    await fs.mkdir(paths.logs, { recursive: true });
    await fs.appendFile(path.join(paths.logs, 'electron.log'), line, 'utf8');
  } catch (_error) {
    // Sin carpeta de registros no hay dónde dejar constancia: la app sigue igual.
  }
}

async function prepareData(selection) {
  const args = ['--prepare-data', seedRoot(), '--data-dir', runtimePaths().data];
  if (!sharedInstallation) args.push('--isolated');
  if (selection !== undefined) args.push('--select', selection);
  return runBackendTool(args);
}

async function runBackendTool(args) {
  const command = backendCommand();
  const invocation = [...command.args.filter((arg) => arg !== '--worker'), ...args];
  return new Promise((resolve, reject) => {
    const child = spawn(command.executable, invocation, {
      windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'], env: backendEnvironment(),
    });
    let output = '';
    let errors = '';
    const timer = setTimeout(() => { child.kill(); reject(new Error('La preparación de datos superó el tiempo de espera. Revisá los respaldos antes de reintentar.')); }, 10 * 60 * 1000);
    child.stdout.on('data', (data) => { output += data.toString('utf8'); });
    child.stderr.on('data', (data) => { errors = (errors + data.toString('utf8')).slice(-8000); });
    child.on('error', (error) => { clearTimeout(timer); reject(error); });
    child.on('close', (code) => {
      clearTimeout(timer);
      if (code !== 0) { reject(new Error(errors.trim().split('\n').at(-1) || 'No se pudieron preparar los datos compartidos.')); return; }
      try { resolve(JSON.parse(output.trim())); } catch (error) { reject(error); }
    });
  });
}

async function ensureLocalData() {
  let result = await prepareData();
  if (result.status === 'existing_confirmation_required') {
    const answer = await dialog.showMessageBox({
      type: 'warning', title: 'Base compartida existente',
      message: 'Ya hay una base en la carpeta compartida.',
      detail: `Ubicación: ${result.data}\nSe verificó su integridad. Confirmá que querés usarla. No se copiarán encima bases de otras cuentas.`,
      buttons: ['Cancelar', 'Usar la base existente'], defaultId: 0, cancelId: 0, noLink: true,
    });
    if (answer.response !== 1) throw new Error('La base existente se conservó sin cambios.');
    result = await prepareData('existing');
  }
  if (result.status === 'selection_required') {
    const response = await dialog.showMessageBox({
      type: 'warning', title: 'Elegir datos para compartir',
      message: 'Hay bases anteriores en más de una cuenta de Windows.',
      detail: 'Se conservaron respaldos completos de cada origen. Elegí cuál usar; no se fusionarán ni se sobrescribirán las bases anteriores.',
      buttons: [...result.candidates.map((entry) => `Usar datos de ${entry.label}`), 'Cancelar'],
      defaultId: result.candidates.length, cancelId: result.candidates.length,
      noLink: true,
    });
    const candidate = result.candidates[response.response];
    if (!candidate) throw new Error('Migración pendiente: no se seleccionó ninguna base. No se creó una base vacía.');
    const confirmation = await dialog.showMessageBox({
      type: 'question', title: 'Confirmar base compartida', message: `Usar los datos de ${candidate.label}`,
      detail: `Origen: ${candidate.source}\nRespaldo: ${candidate.snapshot}\nLas otras bases se conservarán por separado.`,
      buttons: ['Cancelar', 'Usar esta base'], defaultId: 0, cancelId: 0, noLink: true,
    });
    if (confirmation.response !== 1) throw new Error('Migración cancelada. Los datos anteriores siguen intactos.');
    result = await prepareData(candidate.id);
  }
  if (result.status !== 'complete') throw new Error('La migración de datos no finalizó.');
  const paths = runtimePaths();
  await Promise.all(Object.values(paths).map((entry) => fs.mkdir(entry, { recursive: true })));
}

async function installationSecretKey() {
  // Cada instalación firma sus sesiones con una clave propia que no sale del equipo.
  const file = path.join(runtimePaths().config, 'secret_key');
  const stored = await fs.readFile(file, 'utf8').then((value) => value.trim(), () => '');
  if (stored.length >= 50) {
    if (!isWindows) await fs.chmod(file, 0o600).catch(() => {});
    return stored;
  }
  const value = crypto.randomBytes(48).toString('base64url');
  try {
    await fs.writeFile(file, `${value}\n`, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
  } catch (error) {
    if (error.code !== 'EEXIST') throw error;
    return (await fs.readFile(file, 'utf8')).trim();
  }
  if (!isWindows) await fs.chmod(file, 0o600);
  return value;
}

function backendEnvironment() {
  const env = { ...process.env };
  if (!isDevelopment) {
    for (const name of ['PYTHONHOME', 'PYTHONPATH', 'PYTHONSTARTUP']) delete env[name];
  }
  return {
    ...env,
    FUTURO_DATA_DIR: runtimePaths().data,
    FUTURO_SHARED_DATA: sharedInstallation ? '1' : '0',
    FUTURO_BACKUP_POLICY: '1',
    FUTURO_STRICT_EXTERNAL_REFRESH: '0',
    FUTURO_APP_VERSION: app.getVersion(),
    DJANGO_SETTINGS_MODULE: 'porteria.settings',
    DJANGO_DEBUG: '0',
    DJANGO_ALLOWED_HOSTS: 'app.local',
    DJANGO_SECRET_KEY: secretKey,
    PYTHONIOENCODING: 'utf-8',
    PYTHONUNBUFFERED: '1',
  };
}

function rejectPendingBackendRequests(error) {
  for (const pending of pendingBackendRequests.values()) {
    clearTimeout(pending.timer);
    pending.reject(error);
  }
  pendingBackendRequests.clear();
}

function readLines(stream, onLine) {
  // Las respuestas pueden pesar varios MB: se acumulan trozos y se busca el salto sólo en lo nuevo.
  let chunks = [];
  stream.on('data', (data) => {
    let start = 0;
    let index = data.indexOf(10);
    while (index !== -1) {
      chunks.push(data.subarray(start, index));
      const line = Buffer.concat(chunks).toString('utf8').trim();
      chunks = [];
      if (line) onLine(line);
      start = index + 1;
      index = data.indexOf(10, start);
    }
    if (start < data.length) chunks.push(data.subarray(start));
  });
}

function handleBackendMessage(line, onReady) {
  let message;
  try {
    message = JSON.parse(line);
  } catch (_error) {
    void writeLog('ERROR', `Respuesta inválida del motor local: ${line.slice(0, 300)}`);
    return;
  }
  if (message.type === 'ready') {
    onReady();
    return;
  }
  const pending = pendingBackendRequests.get(message.id);
  if (!pending) return;
  pendingBackendRequests.delete(message.id);
  clearTimeout(pending.timer);
  if (message.ok) {
    pending.resolve(message.result);
  } else {
    const detail = backendStderr.trim().slice(-6000);
    pending.reject(new Error([message.error, detail].filter(Boolean).join('\n')));
  }
}

async function launchBackend() {
  const command = backendCommand();
  if (path.isAbsolute(command.executable) && !await exists(command.executable)) {
    throw new Error(isDevelopment
      ? `No se encontró Python en ${command.executable}. Ejecutá "python tareas.py preparar" en la carpeta del proyecto o definí FUTURO_PYTHON.`
      : `Falta el motor local en ${command.executable}. Reinstalá la aplicación.`);
  }

  return new Promise((resolve, reject) => {
    const child = spawn(command.executable, command.args, {
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: backendEnvironment(),
    });
    backendProcess = child;
    backendStderr = '';

    let settled = false;
    const settle = (error) => {
      if (settled) return;
      settled = true;
      clearTimeout(startupTimer);
      if (error) reject(error);
      else resolve();
    };
    // Con muchos datos, la copia previa a una migración puede tardar.
    const startupTimer = setTimeout(() => {
      settle(new Error('El motor local no respondió durante el inicio.'));
      child.kill();
    }, STARTUP_TIMEOUT_MS);

    readLines(child.stdout, (line) => handleBackendMessage(line, () => {
      backendReady = true;
      settle();
    }));
    child.stderr.on('data', (data) => {
      backendStderr = `${backendStderr}${data.toString('utf8')}`.slice(-12000);
    });

    const handleFailure = (error) => {
      settle(error);
      if (backendProcess !== child) return;
      backendProcess = null;
      backendReadyPromise = null;
      backendReady = false;
      rejectPendingBackendRequests(error);
      if (!isQuitting) void writeLog('ERROR', 'El motor local se detuvo', error);
    };
    child.on('error', handleFailure);
    child.on('exit', (code, signal) => {
      handleFailure(new Error(backendStderr.trim().slice(-6000) || `El motor local terminó (${code ?? signal}).`));
    });
  });
}

function startBackend() {
  if (isQuitting) return Promise.reject(new Error('La aplicación se está cerrando.'));
  if (!backendReadyPromise) {
    backendReadyPromise = launchBackend().catch((error) => {
      backendReadyPromise = null;
      throw error;
    });
  }
  return backendReadyPromise;
}

async function sendBackendRequest(payload) {
  await startBackend();
  const child = backendProcess;
  if (!child || !child.stdin.writable) {
    throw new Error('El motor local no está disponible.');
  }

  return new Promise((resolve, reject) => {
    const id = nextBackendRequestId++;
    const timer = setTimeout(() => {
      pendingBackendRequests.delete(id);
      reject(new Error('La operación local superó el tiempo máximo de espera.'));
      // Un motor colgado bloquearía todas las pantallas: se reinicia en la próxima petición.
      if (backendProcess === child) child.kill();
    }, REQUEST_TIMEOUT_MS);
    pendingBackendRequests.set(id, { resolve, reject, timer });
    child.stdin.write(`${JSON.stringify({ id, ...payload })}\n`, 'utf8', (error) => {
      if (!error) return;
      const pending = pendingBackendRequests.get(id);
      if (!pending) return;
      pendingBackendRequests.delete(id);
      clearTimeout(pending.timer);
      pending.reject(error);
    });
  });
}

function stopBackend() {
  isQuitting = true;
  const child = backendProcess;
  backendProcess = null;
  backendReadyPromise = null;
  backendReady = false;
  rejectPendingBackendRequests(new Error('La aplicación se está cerrando.'));
  if (!child || child.exitCode !== null) return Promise.resolve();
  // Al cerrar la entrada, el motor termina la petición en curso y sale solo.
  return new Promise((resolve) => {
    const forceCloseTimer = setTimeout(() => {
      child.kill();
      resolve();
    }, 60000);
    child.once('exit', () => {
      clearTimeout(forceCloseTimer);
      resolve();
    });
    child.stdin.end();
  });
}

function normalizeBackendHeaders(headers, requestUrl) {
  return (headers || []).map(([name, value]) => {
    // Admite los formularios locales sin permitir que otro origen incruste las pantallas.
    if (name.toLowerCase() === 'x-frame-options') return [name, 'SAMEORIGIN'];
    if (name.toLowerCase() !== 'location') return [name, value];
    // Django devuelve redirecciones relativas (por ejemplo, "/"). Chromium
    // necesita una URL absoluta cuando la respuesta proviene de un protocolo
    // personalizado; de lo contrario conserva la pantalla anterior aunque la
    // operación y la sesión se hayan completado correctamente.
    return [name, new URL(value, requestUrl).toString()];
  });
}

function escapeAttribute(value) {
  return String(value).replace(/[&"<>]/g, (character) => ({ '&': '&amp;', '"': '&quot;', '<': '&lt;', '>': '&gt;' })[character]);
}

function isFetchRequest(request) {
  // El protocolo propio no recibe las cabeceras Sec-Fetch-*: app.js marca sus fetch con X-Requested-With.
  const mode = (request.headers.get('sec-fetch-mode') || '').toLowerCase();
  if (mode) return mode !== 'navigate' && mode !== 'nested-navigate';
  return (request.headers.get('x-requested-with') || '').toLowerCase() === 'xmlhttprequest';
}

function redirectDocument(destination, { navigate = true } = {}) {
  // Un fetch no ejecuta el script: app.js lee el destino de la cabecera (o del meta) y lo pide por GET.
  const safeDestination = JSON.stringify(destination).replaceAll('<', '\\u003c');
  const script = navigate ? `<script>window.location.replace(${safeDestination});</script>` : '';
  return new Response(
    `<!doctype html><html><head><meta charset="utf-8"><meta name="futuro-redirect" content="${escapeAttribute(destination)}">`
      + `<style>html{background:#f6f7f3}</style></head><body>${script}</body></html>`,
    {
      status: 200,
      headers: {
        'content-type': 'text/html; charset=utf-8',
        'cache-control': 'no-store',
        'x-futuro-redirect': destination,
      },
    },
  );
}

function textResponse(status, message) {
  const html = `<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Futuro Construcciones</title></head>`
    + `<body style="font-family:system-ui,sans-serif;padding:32px"><h1 style="font-size:20px">${message}</h1>`
    + `<p><a href="${scheme}://app/">Volver al inicio</a></p></body></html>`;
  return new Response(html, { status, headers: { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' } });
}

async function cookieHeader(url) {
  const cookies = await session.defaultSession.cookies.get({ url });
  return cookies.map((cookie) => `${cookie.name}=${cookie.value}`).join('; ');
}

async function storeBackendCookies(headers) {
  for (const [name, value] of headers) {
    if (name.toLowerCase() !== 'set-cookie') continue;
    const [first, ...attributes] = value.split(';').map((part) => part.trim());
    const separator = first.indexOf('=');
    if (separator < 1) continue;
    const cookie = {
      // El almacén de cookies de Chromium exige un esquema cookieable.
      // app.local sólo identifica el almacenamiento interno: no se navega ni se conecta a la red.
      url: 'http://app.local/',
      name: first.slice(0, separator),
      value: first.slice(separator + 1),
      path: '/',
    };
    for (const attribute of attributes) {
      const [rawKey, rawValue = ''] = attribute.split('=', 2);
      const key = rawKey.toLowerCase();
      if (key === 'httponly') cookie.httpOnly = true;
      if (key === 'secure') cookie.secure = true;
      if (key === 'path') cookie.path = rawValue || '/';
      if (key === 'max-age') cookie.expirationDate = Math.floor(Date.now() / 1000) + Number(rawValue);
      if (key === 'samesite') cookie.sameSite = rawValue.toLowerCase() === 'strict' ? 'strict' : rawValue.toLowerCase() === 'none' ? 'no_restriction' : 'lax';
    }
    try {
      await session.defaultSession.cookies.set(cookie);
    } catch (error) {
      if (!String(error && error.message || error).includes('EXCLUDE_OVERWRITE_HTTP_ONLY')) throw error;
      await session.defaultSession.cookies.remove(cookie.url, cookie.name);
      await session.defaultSession.cookies.set(cookie);
    }
  }
}

const MIME_TYPES = {
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json',
  '.map': 'application/json',
  '.html': 'text/html; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.csv': 'text/csv; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.pdf': 'application/pdf',
  '.xls': 'application/vnd.ms-excel',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
};
// Un archivo subido por un usuario nunca se interpreta como página ni como script.
const ACTIVE_EXTENSIONS = new Set(['.html', '.htm', '.xhtml', '.xml', '.svg', '.js', '.mjs']);
// Todo el contenido sale del propio esquema: sin orígenes externos ni plugins.
const CONTENT_SECURITY_POLICY = [
  "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:", "font-src 'self' data:", "connect-src 'self'", "object-src 'none'",
  "base-uri 'self'", "form-action 'self'", "frame-ancestors 'self'",
].join('; ');

async function serveFile(root, encodedPath, { userContent = false } = {}) {
  let relative;
  try {
    relative = decodeURIComponent(encodedPath);
  } catch (_error) {
    return textResponse(400, 'La dirección no es válida.');
  }
  // La ruta resuelta tiene que quedar dentro de su raíz (sin "..", barras invertidas ni unidades).
  const base = path.resolve(root);
  const file = path.resolve(base, relative);
  const inside = path.relative(base, file);
  if (!inside || inside === '..' || inside.startsWith(`..${path.sep}`) || path.isAbsolute(inside)) {
    return textResponse(404, 'No se encontró el archivo.');
  }
  let content;
  try {
    content = await fs.readFile(file);
  } catch (error) {
    if (['ENOENT', 'ENOTDIR', 'EISDIR', 'ERR_INVALID_ARG_VALUE', 'ERR_INVALID_ARG_TYPE'].includes(error.code)) {
      return textResponse(404, 'No se encontró el archivo.');
    }
    await writeLog('ERROR', `No se pudo leer ${file}`, error);
    return textResponse(500, 'No se pudo leer el archivo.');
  }
  const extension = path.extname(file).toLowerCase();
  const headers = { 'x-content-type-options': 'nosniff', 'cache-control': 'no-cache', 'content-security-policy': CONTENT_SECURITY_POLICY };
  if (userContent && ACTIVE_EXTENSIONS.has(extension)) {
    headers['content-type'] = 'application/octet-stream';
    headers['content-disposition'] = 'attachment';
  } else {
    headers['content-type'] = MIME_TYPES[extension] || 'application/octet-stream';
  }
  return new Response(content, { headers });
}

function refreshCurrentScreen() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const current = mainWindow.webContents.getURL();
  const url = current.startsWith(`${scheme}://app/`) ? current : `${scheme}://app/`;
  // loadURL inicia un GET nuevo: reload podría reenviar un POST con errores de validación.
  void mainWindow.loadURL(url).catch((error) => writeLog('ERROR', 'No se pudo refrescar la pantalla', error));
}

async function djangoRequest(request, parsed, body) {
  const headers = {};
  for (const [key, value] of request.headers.entries()) headers[key.toLowerCase()] = value;
  if (!headers.cookie) headers.cookie = await cookieHeader(`http://app.local${parsed.pathname}`);
  const result = await sendBackendRequest({
    type: 'request',
    method: request.method,
    path: parsed.pathname,
    query: parsed.search,
    headers,
    body: body.toString('base64'),
  });
  const stale = (result.headers || []).some(([name]) => name.toLowerCase() === 'x-futuro-stale');
  if (stale) refreshCurrentScreen();
  const restore = (result.headers || []).find(([name]) => name.toLowerCase() === 'x-futuro-restore');
  if (restore && result.status === 202) {
    restoringData = true;
    try {
      await stopBackend();
      await runBackendTool(['--restore-data', restore[1], '--data-dir', runtimePaths().data]);
      secretKey = await installationSecretKey();
      await session.defaultSession.clearStorageData({ storages: ['cookies'] });
    } catch (error) {
      await writeLog('ERROR', 'No se pudo restaurar la copia seleccionada', error);
      dialog.showErrorBox('Restauración de Emergencia', String(error.message || error));
    } finally {
      isQuitting = false;
      try {
        await ensureLocalData();
        secretKey = await installationSecretKey();
        await startBackend();
        lastRevision = (await sendBackendRequest({ type: 'changes' })).revision;
      } catch (error) {
        dialog.showErrorBox('Recuperación pendiente', String(error.message || error));
        app.quit();
        throw error;
      } finally {
        restoringData = false;
      }
    }
    return { status: 302, headers: [['location', `${scheme}://app/configuracion/restaurar-respaldo/`]], body: Buffer.alloc(0) };
  }
  const responseHeaders = normalizeBackendHeaders(result.headers, request.url);
  await storeBackendCookies(responseHeaders);
  return { status: result.status || 500, headers: responseHeaders, body: Buffer.from(result.body || '', 'base64') };
}

function buildResponse(request, result) {
  const { method } = request;
  const location = result.headers.find(([name]) => name.toLowerCase() === 'location');
  if (method !== 'GET' && method !== 'HEAD' && result.status >= 300 && result.status < 400 && location) {
    // Chromium ignora los 3xx de formularios POST generados por
    // protocol.handle(). Entregamos un documento local mínimo que completa
    // la navegación en la misma ventana, después de guardar la sesión.
    return redirectDocument(location[1], { navigate: !isFetchRequest(request) });
  }
  const headers = new Headers();
  for (const [name, value] of result.headers) {
    if (name.toLowerCase() !== 'set-cookie') headers.append(name, value);
  }
  if (!headers.has('content-security-policy')) headers.set('content-security-policy', CONTENT_SECURITY_POLICY);
  const withoutBody = method === 'HEAD' || [204, 205, 304].includes(result.status);
  return new Response(withoutBody ? null : result.body, { status: result.status, headers });
}

function writeKey(request, body) {
  // En multipart cada envío trae otro separador: se quita para reconocer el mismo formulario.
  const boundary = /boundary=("?)([^";]+)\1/i.exec(request.headers.get('content-type') || '');
  const content = boundary ? body.toString('latin1').split(boundary[2]).join('') : body;
  return `${request.method} ${request.url} ${crypto.createHash('sha256').update(content).digest('hex')}`;
}

async function handleLocalRequest(request) {
  if (restoringData) return textResponse(503, 'Restauración en curso. Esperá un momento.');
  let parsed;
  try {
    parsed = new URL(request.url);
  } catch (_error) {
    return textResponse(400, 'La dirección no es válida.');
  }
  if (parsed.host !== 'app') return textResponse(404, 'No se encontró la página.');
  if (parsed.pathname.startsWith('/static/')) return serveFile(staticRoot(), parsed.pathname.slice('/static/'.length));
  // /media/ ya no se lee directo del disco: Django aplica los permisos de cada pantalla.

  try {
    const body = Buffer.from(await request.arrayBuffer());
    if (request.method === 'GET' || request.method === 'HEAD') {
      return buildResponse(request, await djangoRequest(request, parsed, body));
    }
    // Una navegación lenta puede recibir dos Enter o dos clics antes de que la
    // ventana cambie: el mismo envío comparte la respuesta en vez de escribir dos veces.
    // Los envíos distintos siguen su curso (el motor los atiende de a uno).
    const key = writeKey(request, body);
    let pending = activeWrites.get(key);
    if (!pending) {
      pending = djangoRequest(request, parsed, body).finally(() => activeWrites.delete(key));
      activeWrites.set(key, pending);
    }
    return buildResponse(request, await pending);
  } catch (error) {
    await writeLog('ERROR', `Error al procesar ${request.method} ${parsed.pathname}`, error);
    return textResponse(500, 'No se pudo procesar la operación local.');
  }
}

function applicationMenu() {
  // En Windows y Linux los atajos de edición funcionan sin menú; en macOS
  // Cmd+C, Cmd+V y Cmd+Q dependen de estos roles.
  if (!isMac) return null;
  const name = app.name;
  return Menu.buildFromTemplate([
    {
      label: name,
      submenu: [
        { role: 'about', label: `Acerca de ${name}` },
        { type: 'separator' },
        { role: 'hide', label: `Ocultar ${name}` },
        { role: 'hideOthers', label: 'Ocultar otros' },
        { role: 'unhide', label: 'Mostrar todo' },
        { type: 'separator' },
        { role: 'quit', label: `Salir de ${name}` },
      ],
    },
    {
      label: 'Edición',
      submenu: [
        { role: 'undo', label: 'Deshacer' },
        { role: 'redo', label: 'Rehacer' },
        { type: 'separator' },
        { role: 'cut', label: 'Cortar' },
        { role: 'copy', label: 'Copiar' },
        { role: 'paste', label: 'Pegar' },
        { role: 'selectAll', label: 'Seleccionar todo' },
      ],
    },
    {
      label: 'Ventana',
      submenu: [
        { role: 'minimize', label: 'Minimizar' },
        { role: 'zoom', label: 'Zoom' },
        { type: 'separator' },
        { role: 'close', label: 'Cerrar' },
      ],
    },
  ]);
}

function windowFrameOptions() {
  // Windows: barra propia sin marco. macOS: barra integrada con los semáforos del sistema.
  // Linux: marco nativo del escritorio.
  if (isWindows) return { frame: false, thickFrame: true };
  if (isMac) return { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: 14, y: 12 } };
  return {};
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 860,
    minWidth: 1024,
    minHeight: 720,
    show: false,
    title: 'Futuro Construcciones',
    backgroundColor: '#f5f7f6',
    ...windowFrameOptions(),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  const publishWindowState = () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('desktop:window-state', { maximized: mainWindow.isMaximized() });
    }
  };
  mainWindow.on('maximize', publishWindowState);
  mainWindow.on('unmaximize', publishWindowState);
  mainWindow.webContents.on('dom-ready', () => {
    // Las páginas sin la plantilla base (errores, avisos) cargan igual el script de la ventana.
    mainWindow.webContents.executeJavaScript(`(() => {
      if (document.documentElement.dataset.desktopShell || document.querySelector('script[src$="/desktop-shell.js"]')) return;
      const script = document.createElement('script');
      script.src = '/static/flota/desktop-shell.js';
      document.body.appendChild(script);
    })()`).catch(() => {});
  });
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  // La ventana principal sólo navega dentro del esquema propio.
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(`${scheme}://app/`)) event.preventDefault();
  });
  if (!isDevelopment) {
    mainWindow.webContents.on('devtools-opened', () => mainWindow.webContents.closeDevTools());
  }
  if (smokeTestFile) {
    runSmokeTest(mainWindow);
  } else {
    mainWindow.once('ready-to-show', () => mainWindow.show());
  }
  mainWindow.loadURL(`${scheme}://app/`);
}

async function printHtmlDocument(html) {
  if (typeof html !== 'string' || !html.trim() || html.length > 8 * 1024 * 1024) {
    throw new Error('El reporte no se pudo preparar para imprimir.');
  }
  const documentUrl = `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
  const printSession = session.fromPartition('futuro-print', { cache: false });
  printSession.webRequest.onBeforeRequest((details, callback) => {
    const allowed = details.resourceType === 'mainFrame'
      && printDocuments.get(details.webContentsId) === details.url;
    callback({ cancel: !allowed });
  });
  printSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  printSession.setPermissionCheckHandler(() => false);
  const printWindow = new BrowserWindow({
    show: false,
    parent: mainWindow,
    backgroundColor: '#ffffff',
    webPreferences: {
      session: printSession,
      javascript: false,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  const contentsId = printWindow.webContents.id;
  printDocuments.set(contentsId, documentUrl);
  printWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  printWindow.webContents.on('will-navigate', (event, url) => {
    if (url !== documentUrl) event.preventDefault();
  });
  try {
    try {
      await printWindow.loadURL(documentUrl);
    } catch (_error) {
      // El error de Electron incluye la URL y podría mostrar todo el reporte.
      throw new Error('No se pudo abrir el documento de impresión.');
    }
    return await new Promise((resolve, reject) => {
      printWindow.webContents.print(
        {
          silent: false,
          printBackground: true,
          pageSize: 'A4',
          landscape: /@page\s*\{[^}]*landscape/i.test(html),
        },
        (success, failureReason) => {
          if (success) {
            resolve({ ok: true });
          } else if (/cancel/i.test(failureReason || '')) {
            resolve({ ok: false, cancelled: true });
          } else {
            reject(new Error(failureReason || 'No se pudo imprimir el reporte.'));
          }
        },
      );
    });
  } finally {
    printDocuments.delete(contentsId);
    if (!printWindow.isDestroyed()) printWindow.close();
  }
}

function registerHandlers() {
  const defaultSession = session.defaultSession;
  defaultSession.webRequest.onBeforeRequest((details, callback) => {
    const localDownload = details.url.startsWith(`blob:${scheme}://app/`) && details.webContentsId === mainWindow?.webContents.id;
    // Las herramientas de desarrollo sólo se permiten en la app sin empaquetar.
    const devtools = isDevelopment && details.url.startsWith('devtools://');
    const allowed = details.url.startsWith(`${scheme}://`) || devtools || localDownload;
    callback({ cancel: !allowed });
  });
  // La app no usa cámara, micrófono, notificaciones ni ubicación.
  defaultSession.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
  defaultSession.setPermissionCheckHandler(() => false);
  protocol.handle(scheme, handleLocalRequest);

  const fromMainWindow = (event) => mainWindow && !mainWindow.isDestroyed() && event.sender === mainWindow.webContents;
  ipcMain.handle('desktop:version', () => app.getVersion());
  ipcMain.handle('desktop:print-html', (event, html) => {
    if (!fromMainWindow(event)) return { ok: false };
    return printHtmlDocument(html);
  });
  ipcMain.handle('desktop:window-control', (event, action) => {
    if (!fromMainWindow(event)) return false;
    if (action === 'minimize') mainWindow.minimize();
    if (action === 'maximize') mainWindow.isMaximized() ? mainWindow.unmaximize() : mainWindow.maximize();
    if (action === 'close') mainWindow.close();
    return mainWindow.isMaximized();
  });
  ipcMain.handle('desktop:window-state', (event) => ({ maximized: Boolean(fromMainWindow(event) && mainWindow.isMaximized()) }));
}

const SMOKE_TEST_REPORT = `(async () => {
  const status = async (url) => {
    try { return (await fetch(url, { cache: 'no-store' })).status; } catch (error) { return String(error); }
  };
  const sheet = [...document.styleSheets].find((item) => (item.href || '').endsWith('/styles.css'));
  let cssRules = 0;
  try { cssRules = sheet ? sheet.cssRules.length : 0; } catch (_error) { cssRules = -1; }
  const titlebar = document.querySelector('[data-desktop-titlebar]');
  return {
    url: location.href,
    title: document.title,
    screen: Boolean(document.querySelector('form, main')),
    cssRules,
    classes: document.documentElement.className,
    shell: document.documentElement.dataset.desktopShell || '',
    titlebar: titlebar ? getComputedStyle(titlebar).display : 'none',
    windowButtons: document.querySelectorAll('[data-window-action]').length,
    probes: {
      '/static/flota/app.js': [200, await status('/static/flota/app.js')],
      '/static/flota/no-existe.js': [404, await status('/static/flota/no-existe.js')],
      '/static/..%2f..%2fmanage.py': [404, await status('/static/..%2f..%2fmanage.py')],
      '/static/..%2f..%2f..%2fseed%2fconfig%2fsettings.json': [404, await status('/static/..%2f..%2f..%2fseed%2fconfig%2fsettings.json')],
      '/media/..%2fconfig%2fsecret_key': [404, await status('/media/..%2fconfig%2fsecret_key')],
      '/media/..%5cconfig%5csecret_key': [404, await status('/media/..%5cconfig%5csecret_key')],
      '/media/%E0%A4%A': [400, await status('/media/%E0%A4%A')],
    },
  };
})()`;

async function finishSmokeTest(code, error) {
  if (smokeTestFinished) return;
  smokeTestFinished = true;
  if (error) await writeLog('ERROR', 'La prueba de arranque falló', error);
  if (code === 0) {
    // Cierre normal: también ejercita el respaldo de salida y el apagado del motor.
    app.quit();
    return;
  }
  await stopBackend();
  app.exit(code);
}

function runSmokeTest(window) {
  const deadline = setTimeout(() => {
    void finishSmokeTest(1, new Error('La pantalla no terminó de cargar a tiempo.'));
  }, STARTUP_TIMEOUT_MS);
  window.webContents.once('did-fail-load', (_event, code, description, url) => {
    clearTimeout(deadline);
    void finishSmokeTest(1, new Error(`No cargó ${url}: ${description} (${code})`));
  });
  window.webContents.once('did-finish-load', async () => {
    try {
      // Deja terminar imágenes y estilos antes de la captura.
      await new Promise((resolve) => { setTimeout(resolve, 1500); });
      const report = await window.webContents.executeJavaScript(SMOKE_TEST_REPORT);
      const image = await window.webContents.capturePage();
      const png = image.toPNG();
      await fs.mkdir(path.dirname(smokeTestFile), { recursive: true });
      await fs.writeFile(smokeTestFile, png);
      const failedProbes = Object.entries(report.probes).filter(([, [expected, actual]]) => expected !== actual);
      const result = {
        ...report,
        platform: `${process.platform}-${process.arch}`,
        packaged: app.isPackaged,
        userData: runtimePaths().data,
        capture: { file: smokeTestFile, ...image.getSize(), bytes: png.length },
        ok: report.screen && report.cssRules > 0 && !image.isEmpty() && failedProbes.length === 0,
      };
      await fs.writeFile(`${smokeTestFile}.json`, `${JSON.stringify(result, null, 2)}\n`);
      process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
      clearTimeout(deadline);
      const problems = [
        !report.screen && 'la pantalla no tiene contenido',
        report.cssRules <= 0 && 'no cargaron los estilos',
        image.isEmpty() && 'la captura está vacía',
        failedProbes.length && `rutas con respuesta inesperada: ${failedProbes.map(([url]) => url).join(', ')}`,
      ].filter(Boolean);
      await finishSmokeTest(result.ok ? 0 : 1, result.ok ? null : new Error(problems.join('; ')));
    } catch (error) {
      clearTimeout(deadline);
      await finishSmokeTest(1, error);
    }
  });
}

async function startApplication() {
  try {
    await ensureLocalData();
    secretKey = await installationSecretKey();
    await writeLog('INFO', `Aplicación iniciada (${app.getVersion()}, ${process.platform}-${process.arch})`);
    registerHandlers();
    if (isMac) app.setAboutPanelOptions({ applicationName: 'Futuro Construcciones', applicationVersion: app.getVersion() });
    Menu.setApplicationMenu(applicationMenu());
    await startBackend();
    await writeLog('INFO', 'Motor local listo');
    lastRevision = (await sendBackendRequest({ type: 'changes' })).revision;
    createWindow();
    // Cada inicio y navegación consulta SQLite. Sin recargas que descarten formularios.
  } catch (error) {
    await writeLog('ERROR', 'No se pudo iniciar la aplicación local', error);
    if (smokeTestFile) {
      await finishSmokeTest(1);
      return;
    }
    const reason = String(error && error.message || error).split('\n')[0];
    dialog.showErrorBox('Futuro Construcciones', `No se pudo iniciar el motor local.\n\n${reason}\n\nRegistros: ${runtimePaths().logs}`);
    app.quit();
  }
}

if (!app.requestSingleInstanceLock()) {
  // Ya hay una ventana abierta con estos datos: esa instancia recibe el foco.
  // Una prueba de arranque que no pudo correr no cuenta como aprobada.
  if (smokeTestFile) process.stderr.write('Ya hay una instancia abierta con estos datos: la prueba no se ejecutó.\n');
  app.exit(smokeTestFile ? 1 : 0);
} else {
  app.on('second-instance', () => {
    if (smokeTestFile || !mainWindow || mainWindow.isDestroyed()) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });
  app.whenReady().then(startApplication);
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', (event) => {
    if (shutdownStarted) return;
    event.preventDefault();
    shutdownStarted = true;
    if (changeTimer) clearInterval(changeTimer);
    void (async () => {
      await stopBackend();
      await writeLog('INFO', 'Aplicación cerrada');
      app.quit();
    })();
  });
}
