"""Per-session keeper: starts the authorized ZapFast edition without opening it."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import time
from collector import load_config, root_dir
from windows_security import current_sid


def processes():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    class Entry(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('usage', w.DWORD), ('pid', w.DWORD),
                    ('heap', ctypes.c_size_t), ('module', w.DWORD), ('threads', w.DWORD),
                    ('parent', w.DWORD), ('priority', w.LONG), ('flags', w.DWORD), ('exe', w.WCHAR*260)]
    kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
    kernel.Process32FirstW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    entry = Entry(); entry.size = ctypes.sizeof(entry)
    own_session = w.DWORD(); kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(own_session))
    result = []
    try:
        ok = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            session = w.DWORD()
            if entry.exe.casefold() == 'zapfast.exe' and kernel.ProcessIdToSessionId(entry.pid, ctypes.byref(session)) and session.value == own_session.value:
                handle = kernel.OpenProcess(0x1000, False, entry.pid)
                if handle:
                    try:
                        path = ctypes.create_unicode_buffer(32768); size = w.DWORD(len(path))
                        if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                            result.append(Path(path.value))
                    finally:
                        kernel.CloseHandle(handle)
            ok = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return result


def run():
    config = load_config()
    if current_sid() not in config['writer_sids']:
        return
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = w.HANDLE
    mutex = kernel.CreateMutexW(None, False, 'Local\\FuturoArchivoSupervisor')
    if ctypes.get_last_error() == 183:
        return
    target = Path(config['zapfast_path']).resolve()
    env = os.environ.copy(); env['FUTURO_FICHADOR_BRIDGE'] = '1'
    while True:
        try:
            running = processes()
            if not any(p.resolve() == target for p in running):
                # Ask the previous copy in THIS session to quit gracefully; no forced kill.
                for previous in running:
                    subprocess.run([str(previous), 'quit'], env=env, timeout=15,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                if running:
                    time.sleep(3)
                if not processes():
                    subprocess.Popen([str(target), '--start-hidden'], env=env,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            error = ''
        except Exception as exc:
            error = 'Supervisor: ' + type(exc).__name__
        status = Path(os.environ['LOCALAPPDATA']) / 'FuturoArchivo/supervisor.txt'
        status.parent.mkdir(parents=True, exist_ok=True)
        status.write_text(error or 'Supervisión activa', encoding='utf-8')
        time.sleep(10)
