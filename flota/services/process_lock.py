"""Candados entre procesos liberados por el sistema incluso tras un cierre abrupto."""
import os
import time
from contextlib import contextmanager
from pathlib import Path


class StorageBusy(RuntimeError):
    pass


@contextmanager
def storage_lock(root, name, *, shared=False, timeout=30):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, 'a+b')
    deadline = time.monotonic() + timeout
    if os.name == 'nt':
        import ctypes
        import msvcrt
        from ctypes import wintypes

        class Overlapped(ctypes.Structure):
            _fields_ = [('Internal', ctypes.c_size_t), ('InternalHigh', ctypes.c_size_t),
                        ('Offset', wintypes.DWORD), ('OffsetHigh', wintypes.DWORD),
                        ('hEvent', wintypes.HANDLE)]

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(Overlapped)]
        kernel.UnlockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                       wintypes.DWORD, ctypes.POINTER(Overlapped)]
        native = wintypes.HANDLE(msvcrt.get_osfhandle(handle.fileno()))
        overlap = Overlapped()

        def acquire():
            if not kernel.LockFileEx(native, 1 | (0 if shared else 2), 0, 1, 0, ctypes.byref(overlap)):
                code = ctypes.get_last_error()
                if code not in (33, 158):
                    raise ctypes.WinError(code)
                return False
            return True

        def release():
            kernel.UnlockFileEx(native, 0, 1, 0, ctypes.byref(overlap))
    else:
        import fcntl

        def acquire():
            try:
                fcntl.flock(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                return False

        def release():
            fcntl.flock(handle, fcntl.LOCK_UN)

    acquired = False
    try:
        while not acquire():
            if time.monotonic() >= deadline:
                raise StorageBusy('Cerrá Futuro Construcciones en todas las cuentas de Windows y reintentá.')
            time.sleep(0.1)
        acquired = True
        yield
    finally:
        if acquired:
            release()
        handle.close()
