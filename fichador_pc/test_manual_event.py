import os
import subprocess
import unittest
import uuid

from manual_event import ManualEvent


@unittest.skipUnless(os.name == 'nt', 'Windows event IPC')
class ManualEventTest(unittest.TestCase):
    def test_powershell_modify_only_signal_is_consumed_once(self):
        name = 'Global\\FuturoFichadorTest-' + uuid.uuid4().hex
        event = ManualEvent(name)
        try:
            self.assertFalse(event.requested())
            command = ("$e=[System.Threading.EventWaitHandle]::OpenExisting('" + name +
                "',[System.Security.AccessControl.EventWaitHandleRights]::Modify); "
                "try { $e.Set() | Out-Null; $e.Set() | Out-Null } finally { $e.Dispose() }")
            subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                check=True, capture_output=True, timeout=15)
            self.assertTrue(event.requested())
            self.assertFalse(event.requested())
        finally:
            event.close()
