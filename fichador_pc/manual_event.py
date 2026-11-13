"""One cross-session signal; users can request a send but cannot read secrets."""
import ctypes
from ctypes import wintypes

NAME = 'Global\\FuturoFichadorEnviar'


class ManualEvent:
    def __init__(self, name=NAME):
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        advapi = ctypes.WinDLL('advapi32', use_last_error=True)

        class SecurityAttributes(ctypes.Structure):
            _fields_ = [('length', wintypes.DWORD), ('descriptor', wintypes.LPVOID), ('inherit', wintypes.BOOL)]

        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID), ctypes.POINTER(wintypes.DWORD)]
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        self.kernel.CreateEventW.argtypes = [ctypes.POINTER(SecurityAttributes), wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.CreateEventW.restype = wintypes.HANDLE
        self.kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel.WaitForSingleObject.restype = wintypes.DWORD
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.LocalFree.argtypes = [wintypes.LPVOID]
        self.kernel.LocalFree.restype = wintypes.LPVOID
        descriptor = wintypes.LPVOID()
        # Medium label lets Garita signal an event created by the SYSTEM worker.
        # Ordinary users get only EVENT_MODIFY_STATE, never access to private data.
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                'D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;0x00000002;;;BU)S:(ML;;NW;;;ME)', 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
            self.handle = self.kernel.CreateEventW(ctypes.byref(attrs), False, False, name)
            if not self.handle:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.kernel.LocalFree(descriptor)

    def requested(self):
        result = self.kernel.WaitForSingleObject(self.handle, 0)
        if result == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
        return result == 0

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None
