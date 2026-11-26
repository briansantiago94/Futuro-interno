"""Independent, read-only conversation viewer. Windows Santiago only."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from collector import load_config, root_dir
from vault import Vault
from windows_security import require_reader


def content_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        lines = []
        for key, value in content.items():
            if key in ('body', 'text', 'caption', 'title', 'description', 'url', 'name') and isinstance(value, str):
                lines.append(value)
            elif isinstance(value, dict):
                text = content_text(value)
                if text:
                    lines.append(text)
        return '\n'.join(dict.fromkeys(lines)) or 'Adjunto o contenido conservado'
    return 'Contenido conservado'


class Viewer:
    def __init__(self, window, vault, config):
        self.window, self.vault, self.config = window, vault, config
        self.selected = None; self.conversations = {}; self.rows = []; self.index = {}
        window.title('Archivo local · Santiago'); window.geometry('1120x760'); window.minsize(850, 580)
        window.configure(bg='#0f172a')
        style = ttk.Style(); style.theme_use('clam')
        style.configure('TFrame', background='#0f172a')
        style.configure('TLabel', background='#0f172a', foreground='#e2e8f0', font=('Segoe UI', 10))
        style.configure('TButton', padding=8, font=('Segoe UI', 10))
        style.configure('TCheckbutton', background='#0f172a', foreground='#e2e8f0')
        style.map('TCheckbutton', background=[('active', '#1e293b')], foreground=[('active', '#f1f5f9')])
        style.configure('TEntry', fieldbackground='#1e293b', foreground='#f1f5f9', insertcolor='#f1f5f9')
        style.configure('Treeview', background='#1e293b', fieldbackground='#1e293b', foreground='#e2e8f0', rowheight=40, font=('Segoe UI', 10))
        style.map('Treeview', background=[('selected', '#1d4f48')])
        menu = tk.Menu(window)
        archive = tk.Menu(menu, tearoff=False); archive.add_command(label='Actualizar', command=self.refresh)
        archive.add_separator(); archive.add_command(label='Salir', command=window.destroy)
        menu.add_cascade(label='Archivo local', menu=archive)
        menu.add_command(label='Estado de captura', command=self.status)
        window.config(menu=menu)
        header = ttk.Frame(window, padding=18); header.pack(fill='x')
        ttk.Label(header, text='Archivo local de WhatsApp', font=('Segoe UI', 19, 'bold')).pack(anchor='w')
        ttk.Label(header, text='Solo Santiago · Copias conservadas aunque se borren de WhatsApp').pack(anchor='w', pady=(4, 12))
        self.search = tk.StringVar(); self.deleted = tk.BooleanVar()
        entry = ttk.Entry(header, textvariable=self.search); entry.pack(side='left', fill='x', expand=True)
        entry.bind('<Return>', lambda e: self.refresh())
        ttk.Button(header, text='Buscar', command=self.refresh).pack(side='left', padx=8)
        ttk.Checkbutton(header, text='Solo eliminados', variable=self.deleted, command=self.refresh).pack(side='left')
        self.footer = ttk.Label(window, text='Cargando archivo…', padding=(18, 5)); self.footer.pack(side='bottom', fill='x')
        split = ttk.Panedwindow(window, orient='horizontal'); split.pack(fill='both', expand=True, padx=18, pady=(0, 12))
        left = ttk.Frame(split); right = ttk.Frame(split); split.add(left, weight=1); split.add(right, weight=3)
        self.chats = ttk.Treeview(left, show='tree', selectmode='browse'); self.chats.pack(fill='both', expand=True)
        self.chats.bind('<<TreeviewSelect>>', self.choose_chat)
        self.title = ttk.Label(right, text='Elegí una conversación', font=('Segoe UI', 15, 'bold'))
        self.title.pack(anchor='w', padx=14, pady=8)
        self.messages = ttk.Treeview(right, columns=('date', 'body', 'state'), show='headings', selectmode='browse', height=7)
        for key, label, width in (('date', 'Fecha', 140), ('body', 'Mensaje', 400), ('state', 'Archivo', 120)):
            self.messages.heading(key, text=label); self.messages.column(key, width=width, minwidth=80)
        self.messages.pack(fill='both', expand=True, padx=14)
        self.messages.bind('<<TreeviewSelect>>', self.choose_message)
        self.details = tk.Text(right, height=5, wrap='word', bg='#172338', fg='#e2e8f0', relief='flat', font=('Segoe UI', 11))
        self.details.pack(fill='x', padx=14, pady=10); self.details.configure(state='disabled')
        self.files = ttk.Frame(right); self.files.pack(fill='x', padx=14, pady=(0, 10))
        self.refresh()
        window.after(5000, self.periodic)

    def refresh(self):
        self.rows = self.vault.rows(self.search.get().strip(), self.deleted.get())
        self.conversations = {}
        for row in self.rows:
            key = (row['account'], row['chat']); self.conversations.setdefault(key, []).append(row)
        self.chats.delete(*self.chats.get_children()); self.index = {}
        for i, (key, rows) in enumerate(sorted(self.conversations.items(), key=lambda item: item[1][-1]['stamp'], reverse=True)):
            self.index[str(i)] = key
            self.chats.insert('', 'end', iid=str(i), text=f"{rows[-1]['name']}  ·  {len(rows)}")
            if key == self.selected:
                self.chats.selection_set(str(i))
        self.footer.config(text=f'{len(self.conversations)} conversaciones · {len(self.rows)} mensajes · Sin borrado automático')
        if self.selected in self.conversations:
            self.render_messages()
        else:
            self.selected = None
            self.title.config(text='Elegí una conversación' if self.rows else 'Sin resultados' if self.search.get() or self.deleted.get() else 'Todavía no hay mensajes archivados')
            self.messages.delete(*self.messages.get_children())
            self.details.config(state='normal'); self.details.delete('1.0', 'end'); self.details.config(state='disabled')
            for child in self.files.winfo_children(): child.destroy()

    def choose_chat(self, event=None):
        selection = self.chats.selection()
        if selection:
            self.selected = self.index[selection[0]]; self.render_messages()

    def render_messages(self):
        rows = self.conversations[self.selected]
        self.title.config(text=rows[-1]['name'])
        selected = self.messages.selection()
        self.messages.delete(*self.messages.get_children())
        for row in rows:
            self.messages.insert('', 'end', iid=row['id'], values=(
                datetime.fromtimestamp(row['stamp']).strftime('%d/%m/%Y %H:%M'),
                content_text(row['message'].get('content')).replace('\n', ' ')[:180],
                'Borrado en WhatsApp' if row['deleted'] else 'Conservado'))
        if selected and self.messages.exists(selected[0]):
            self.messages.selection_set(selected[0])

    def choose_message(self, event=None):
        selection = self.messages.selection()
        if not selection:
            return
        row = next(r for r in self.rows if r['id'] == selection[0])
        sender = row['message'].get('sender_name') or row['message'].get('sender', '')
        text = ('Enviado por mí' if row['message'].get('from_me') else str(sender)) + '\n\n'
        text += content_text(row['message'].get('content'))
        if row['deleted']:
            text += '\n\nEliminado en WhatsApp; esta copia local se conserva.'
        self.details.config(state='normal'); self.details.delete('1.0', 'end'); self.details.insert('1.0', text); self.details.config(state='disabled')
        for child in self.files.winfo_children(): child.destroy()
        files = self.vault.attachments(row['id'])
        for digest, name, total, arrived in files:
            ttk.Button(self.files, text=f'Guardar {name}' if arrived == total else f'{name}: pendiente ({arrived}/{total})',
                       state='normal' if arrived == total else 'disabled',
                       command=lambda d=digest,n=name: self.export(d, n)).pack(anchor='w', pady=2)
        if not files and row['message'].get('content') not in (None, 'Revoked'):
            ttk.Label(self.files, text='Los adjuntos se incorporan cuando finaliza su descarga verificada.').pack(anchor='w')

    def export(self, digest, name):
        path = filedialog.asksaveasfilename(initialfile=Path(name.replace('\\', '/')).name)
        if path:
            try: self.vault.export(digest, path)
            except Exception as exc: messagebox.showerror('No se pudo guardar', str(exc))

    def status(self):
        try:
            status = json.loads((root_dir() / 'estado.json').read_text())
            at = datetime.fromtimestamp(status['at']).strftime('%d/%m/%Y %H:%M:%S')
            text = f"Última recepción del recolector: {at}\n{status.get('error') or 'Recolector activo'}"
        except (OSError, ValueError, KeyError):
            text = 'El recolector todavía no publicó su estado. Revisá la tarea de Windows.'
        messagebox.showinfo('Estado de captura', text + '\nLa PC debe estar encendida y ZapFast vinculado y conectado.\nNo se recupera contenido que nunca llegó a ZapFast.')

    def periodic(self):
        try:
            revision = self.vault.db.execute('SELECT count(*) FROM receipts').fetchone()[0]
            if revision != getattr(self, '_revision', None):
                self._revision = revision; self.refresh()
        except Exception: self.footer.config(text='No se pudo actualizar. El archivo existente se conserva.')
        self.window.after(5000, self.periodic)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--collector', action='store_true'); parser.add_argument('--watchdog', action='store_true')
    args = parser.parse_args()
    if args.collector or args.watchdog:
        try:
            if args.collector:
                from collector import run
            else:
                from watchdog import run
            run()
        except Exception:
            # A SYSTEM task cannot dismiss PyInstaller's GUI error dialog.
            # Exit so Task Scheduler can restart it instead of leaving it stuck.
            raise SystemExit(1) from None
        return
    window = tk.Tk(); window.withdraw()
    try:
        config = load_config(); require_reader(config)
        vault = Vault(root_dir() / 'privado/archivo.sqlite3', reader_config=config)
        Viewer(window, vault, config); window.deiconify(); window.mainloop(); vault.close()
    except Exception as exc:
        messagebox.showerror('Archivo local', str(exc)); window.destroy()


if __name__ == '__main__': main()
