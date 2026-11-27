import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import watchdog

class StopFixture(Exception):pass

class SupervisorTests(unittest.TestCase):
    def exercise(self,kind):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve();target=root/'new/zapfast.exe';old=root/'old/zapfast.exe'
            samples={'empty':[[],[]], 'current':[[target]], 'old':[[old],[]], 'busy':[[old],[old]]}
            config={'writer_sids':['fixture-sid'],'zapfast_path':str(target)}
            def sleep(seconds):
                if seconds==10:raise StopFixture()
            kernel=SimpleNamespace(CreateMutexW=Mock(return_value=1))
            with patch.object(watchdog,'load_config',return_value=config), \
                 patch.object(watchdog,'current_sid',return_value='fixture-sid'), \
                 patch.object(watchdog,'processes',side_effect=samples[kind]), \
                 patch.object(watchdog.ctypes,'WinDLL',return_value=kernel), \
                 patch.object(watchdog.ctypes,'get_last_error',return_value=0), \
                 patch.object(watchdog.time,'sleep',side_effect=sleep), \
                 patch.object(watchdog.subprocess,'Popen') as start, \
                 patch.object(watchdog.subprocess,'run') as quit_old, \
                 patch.dict(os.environ,{'LOCALAPPDATA':directory}):
                with self.assertRaises(StopFixture):watchdog.run()
                if kind in ('empty','old'):
                    start.assert_called_once()
                    self.assertEqual(start.call_args.args[0],[str(target),'--start-hidden'])
                    self.assertEqual(start.call_args.kwargs['env']['FUTURO_FICHADOR_BRIDGE'],'1')
                else:start.assert_not_called()
                if kind in ('old','busy'):
                    quit_old.assert_called_once()
                    self.assertEqual(quit_old.call_args.args[0],[str(old),'quit'])
                else:quit_old.assert_not_called()
    def test_starts_without_click(self):self.exercise('empty')
    def test_does_not_duplicate_running_receiver(self):self.exercise('current')
    def test_gracefully_replaces_previous_edition(self):self.exercise('old')
    def test_never_forces_a_busy_previous_receiver(self):self.exercise('busy')
    def test_denies_unknown_windows_account(self):
        with patch.object(watchdog,'load_config',return_value={'writer_sids':['allowed']}), \
             patch.object(watchdog,'current_sid',return_value='other'), \
             patch.object(watchdog,'processes') as processes:
            watchdog.run();processes.assert_not_called()

if __name__=='__main__':unittest.main()
