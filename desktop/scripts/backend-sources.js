// Huella de las fuentes que entran en el motor compilado: detecta un motor desactualizado.
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const desktopRoot = path.resolve(__dirname, '..');
const projectRoot = path.resolve(desktopRoot, '..');

function* walk(directory) {
  const entries = fs.readdirSync(directory, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
  for (const entry of entries) {
    if (entry.name.startsWith('.') || entry.name === '__pycache__') continue;
    const file = path.join(directory, entry.name);
    if (entry.isDirectory()) yield* walk(file);
    else if (entry.isFile()) yield file;
  }
}

function isBackendSource(relative) {
  const parts = relative.split('/');
  const name = parts[parts.length - 1];
  if (parts.includes('static') || name.includes('.backup_antes_')) return false;
  if (name === 'tests.py' || name.startsWith('test_')) return false;
  return name.endsWith('.py') || parts.includes('templates');
}

function backendSourcesHash() {
  const files = [];
  for (const top of ['flota', 'porteria']) {
    for (const file of walk(path.join(projectRoot, top))) {
      const relative = path.relative(projectRoot, file).split(path.sep).join('/');
      if (isBackendSource(relative)) files.push(relative);
    }
  }
  files.push('desktop/backend/desktop_wsgi.py', 'desktop/backend/futuro-backend.spec', 'flota/static/flota/brand-logo.png');
  const hash = crypto.createHash('sha256');
  for (const relative of files.sort()) {
    hash.update(`${relative}\0`);
    hash.update(fs.readFileSync(path.join(projectRoot, relative)));
    hash.update('\0');
  }
  return hash.digest('hex');
}

module.exports = { backendSourcesHash, desktopRoot, projectRoot };
