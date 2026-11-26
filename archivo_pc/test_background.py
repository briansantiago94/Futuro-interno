import sys
import unittest
from unittest.mock import patch
import app


class BackgroundTests(unittest.TestCase):
    def test_startup_failure_exits_for_scheduler_restart_without_gui(self):
        for mode,module in (('--collector','collector'),('--watchdog','watchdog')):
            with self.subTest(mode=mode), patch.object(sys,'argv',['archive',mode]), \
                 patch(module+'.run',side_effect=RuntimeError('fixture startup failure')), \
                 patch.object(app.tk,'Tk') as create_window:
                with self.assertRaises(SystemExit) as result:app.main()
                self.assertEqual(result.exception.code,1)
                create_window.assert_not_called()

    def test_successful_background_job_never_opens_a_window(self):
        for mode,module in (('--collector','collector'),('--watchdog','watchdog')):
            with self.subTest(mode=mode), patch.object(sys,'argv',['archive',mode]), \
                 patch(module+'.run') as run, patch.object(app.tk,'Tk') as create_window:
                app.main();run.assert_called_once();create_window.assert_not_called()
