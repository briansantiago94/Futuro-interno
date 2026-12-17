// Ventana de escritorio de Futuro Construcciones: muestra la web publicada, con la misma base
// que el navegador y el teléfono. No guarda datos de negocio en la PC ni ejecuta un motor local.
// Sin internet, la web abre Portería sin conexión (service worker) y envía la cola al volver.
const { app, BrowserWindow, Menu, session, ipcMain, shell } = require('electron');
const { promises: fs } = require('node:fs');
const crypto = require('node:crypto');
const { execFileSync } = require('node:child_process');
const path = require('node:path');

const isDevelopment = !app.isPackaged;
const isWindows = process.platform === 'win32';
const isMac = process.platform === 'darwin';
// Sólo en desarrollo se puede apuntar a otra web (por ejemplo, un servidor local de prueba).
const WEB_URL = new URL((isDevelopment && process.env.FUTURO_WEB_URL) || 'https://futurogarita.vercel.app/');
const WEB_ORIGIN = WEB_URL.origin;
const OFFLINE_PAGE = path.join(__dirname, 'sin-conexion.html');
const RETRY_MS = 15000;
// Es la carpeta que ya usan las instalaciones: conserva cookies, caché y la cola sin conexión.
const DATA_FOLDER = 'futuro-construcciones-desktop';
const PRODUCT_ID = 'ar.com.futuroconstrucciones.gestion';
if (isWindows) app.setAppUserModelId(PRODUCT_ID);

let mainWindow;
let retryTimer = null;
let showingOfflinePage = false;
// Documentos permitidos únicamente en la sesión aislada de impresión.
const printDocuments = new Map();

if (process.env.FUTURO_USER_DATA_DIR) {
  app.setPath('userData', path.resolve(process.env.FUTURO_USER_DATA_DIR));
} else {
  app.setPath('userData', path.join(app.getPath('appData'), isDevelopment ? `${DATA_FOLDER}-desarrollo` : DATA_FOLDER));
}

async function writeLog(level, message, error) {
  const detail = error ? ` ${error.stack || error.message || error}` : '';
  const line = `${new Date().toISOString()} ${level} ${message}${detail}\n`;
  try {
    const logs = path.join(app.getPath('userData'), 'logs');
    await fs.mkdir(logs, { recursive: true });
    await fs.appendFile(path.join(logs, 'electron.log'), line, 'utf8');
  } catch (_error) {
    // Sin carpeta de registros no hay dónde dejar constancia: la app sigue igual.
  }
}

function isWebUrl(url) {
  try {
    return new URL(url).origin === WEB_ORIGIN;
  } catch (_error) {
    return false;
  }
}

function openOutside(url) {
  // Los enlaces que salen de la web (por ejemplo, la verificación de Google) se abren en el navegador.
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'https:' || parsed.protocol === 'mailto:') void shell.openExternal(parsed.toString());
  } catch (_error) {
    // Dirección inválida: se ignora.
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

function stopRetrying() {
  if (retryTimer) clearInterval(retryTimer);
  retryTimer = null;
}

function loadWeb(url = WEB_URL.toString()) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  showingOfflinePage = false;
  stopRetrying();
  void mainWindow.loadURL(url).catch(() => { /* did-fail-load muestra el aviso */ });
}

async function webReachable() {
  try {
    const response = await session.defaultSession.fetch(new URL('/sw.js', WEB_ORIGIN).toString(), { method: 'HEAD', cache: 'no-store' });
    return response.ok;
  } catch (_error) {
    return false;
  }
}

function showOfflinePage() {
  // Sólo pasa la primera vez que se abre sin internet en esta PC: después la web queda guardada
  // y el service worker abre Portería sin conexión por su cuenta.
  if (!mainWindow || mainWindow.isDestroyed() || showingOfflinePage) return;
  showingOfflinePage = true;
  void mainWindow.loadFile(OFFLINE_PAGE).catch(() => {});
  stopRetrying();
  retryTimer = setInterval(async () => {
    if (await webReachable()) loadWeb();
  }, RETRY_MS);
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
  // Ventanas nuevas: las de la web se abren en la misma ventana; el resto, en el navegador.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isWebUrl(url)) loadWeb(url);
    else openOutside(url);
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (isWebUrl(url)) return;
    event.preventDefault();
    openOutside(url);
  });
  mainWindow.webContents.on('did-fail-load', (_event, code, _description, url, isMainFrame) => {
    // -3 es una navegación cancelada por otra (normal al cambiar de pantalla rápido).
    if (!isMainFrame || code === -3) return;
    void writeLog('WARN', `No cargó ${url} (${code})`);
    showOfflinePage();
  });
  mainWindow.webContents.on('render-process-gone', (_event, details) => {
    void writeLog('ERROR', `La pantalla se cerró (${details.reason})`);
    if (details.reason !== 'clean-exit') loadWeb();
  });
  if (!isDevelopment) {
    mainWindow.webContents.on('devtools-opened', () => mainWindow.webContents.closeDevTools());
  }
  mainWindow.once('ready-to-show', () => mainWindow.show());
  loadWeb();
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

// Número de equipo: identificador del hardware/instalación, cifrado con SHA-256 antes de salir
// de la PC. La web lo usa para atar los equipos de confianza a esta máquina: una llave
// copiada a otra PC no entra. Nunca se envía el identificador original.
function readMachineId() {
  try {
    if (isWindows) {
      const out = execFileSync('reg', ['query', 'HKLM\\SOFTWARE\\Microsoft\\Cryptography', '/v', 'MachineGuid'],
        { encoding: 'utf8', timeout: 3000, windowsHide: true });
      return (out.match(/MachineGuid\s+REG_SZ\s+([0-9a-fA-F-]+)/) || [])[1] || '';
    }
    if (isMac) {
      const out = execFileSync('ioreg', ['-rd1', '-c', 'IOPlatformExpertDevice'], { encoding: 'utf8', timeout: 3000 });
      return (out.match(/"IOPlatformUUID" = "([^"]+)"/) || [])[1] || '';
    }
    return require('node:fs').readFileSync('/etc/machine-id', 'utf8').trim();
  } catch (_error) {
    return '';
  }
}

function equipmentId() {
  const raw = readMachineId();
  return raw ? crypto.createHash('sha256').update(`futuro-equipo:${raw.toLowerCase()}`).digest('hex') : '';
}

function sendEquipmentId() {
  const id = equipmentId();
  const webRequest = session.defaultSession.webRequest;
  if (!id || !webRequest?.onBeforeSendHeaders) {
    void writeLog('WARN', 'No se pudo leer el número de equipo: los equipos de confianza no van a funcionar en esta PC.');
    return;
  }
  // Sólo a la web propia; nunca a otros sitios.
  webRequest.onBeforeSendHeaders({ urls: [`${WEB_ORIGIN}/*`] }, (details, callback) => {
    callback({ requestHeaders: { ...details.requestHeaders, 'X-Futuro-Equipo': id } });
  });
}

function registerHandlers() {
  // La app no usa cámara, micrófono, notificaciones ni ubicación.
  session.defaultSession.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
  session.defaultSession.setPermissionCheckHandler(() => false);

  const fromMainWindow = (event) => mainWindow && !mainWindow.isDestroyed() && event.sender === mainWindow.webContents;
  // Sólo la web publicada y el aviso local sin conexión hablan con la ventana.
  const trusted = (event) => fromMainWindow(event) && (isWebUrl(event.senderFrame?.url || '') || showingOfflinePage);
  ipcMain.handle('desktop:version', () => app.getVersion());
  ipcMain.handle('desktop:print-html', (event, html) => {
    if (!trusted(event)) return { ok: false };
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
  ipcMain.handle('desktop:retry', (event) => {
    if (fromMainWindow(event)) loadWeb();
    return true;
  });
}

function startApplication() {
  void writeLog('INFO', `Aplicación iniciada (${app.getVersion()}, ${process.platform}-${process.arch}) con ${WEB_ORIGIN}`);
  registerHandlers();
  sendEquipmentId();
  if (isMac) app.setAboutPanelOptions({ applicationName: 'Futuro Construcciones', applicationVersion: app.getVersion() });
  Menu.setApplicationMenu(applicationMenu());
  createWindow();
}

if (!app.requestSingleInstanceLock()) {
  // Ya hay una ventana abierta: esa instancia recibe el foco.
  app.exit(0);
} else {
  app.on('second-instance', () => {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });
  app.whenReady().then(startApplication);
  app.on('window-all-closed', () => app.quit());
}
