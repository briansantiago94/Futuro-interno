"""Windows identity and authenticated DPAPI blobs. No credential export."""
import ctypes
from ctypes import wintypes as w
import os


class Blob(ctypes.Structure):
    _fields_ = [('size', w.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def crypt(data, decrypt=False):
    if os.name != 'nt':
        raise OSError('Windows requerido; no hay almacenamiento sin cifrar')
    raw = ctypes.create_string_buffer(data)
    # Keep raw alive in this frame; casting its address avoids a ctypes
    # _objects cycle that retained large buffers until cyclic collection.
    source = Blob(len(data), ctypes.cast(ctypes.addressof(raw), ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    function = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    # LOCAL_MACHINE + UI_FORBIDDEN; access to the vault is separately enforced by NTFS.
    flags = 1 if decrypt else 5
    if not function(ctypes.byref(source), None, None, None, None, flags, ctypes.byref(target)):
        raise OSError('No se pudo validar el archivo cifrado')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(target.data)


def current_sid():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    advapi = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel.GetCurrentProcess.restype = w.HANDLE
    advapi.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    advapi.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    token, needed = w.HANDLE(), w.DWORD()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
        raise OSError('No se pudo verificar la identidad de Windows')
    try:
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        buffer = ctypes.create_string_buffer(needed.value)
        if not advapi.GetTokenInformation(token, 1, buffer, len(buffer), ctypes.byref(needed)):
            raise OSError('Identidad de Windows no disponible')
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        text = w.LPWSTR()
        advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.LPWSTR)]
        if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise OSError('SID no disponible')
        try:
            return text.value
        finally:
            kernel.LocalFree(text)
    finally:
        kernel.CloseHandle(token)


def require_reader(config):
    if current_sid() != config['reader_sid']:
        raise PermissionError('El archivo local solo se puede abrir desde Windows Santiago.')
