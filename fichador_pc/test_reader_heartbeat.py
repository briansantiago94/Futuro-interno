"""Run the real reader loop without main(), installation, network or hardware."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


class ReaderHeartbeatTests(unittest.TestCase):
    def test_heartbeat_is_written_when_read_succeeds_or_fails(self):
        source = Path(__file__).with_name('agente.py').read_text(encoding='utf-8-sig')
        tree = ast.parse(source)
        reader = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'reader')
        code = compile(ast.Module(body=[reader], type_ignores=[]), '<reader-test>', 'exec')
        for failure in (None, OSError('clock offline')):
            with self.subTest(failure=failure):
                worker = Mock()
                worker.read_clock.side_effect = failure
                status = SimpleNamespace(status={}, snapshot_lock=object())
                class StopLoop(BaseException):
                    pass
                env = dict(Agent=Mock(return_value=worker), root=None, config={}, token='', agent=status,
                           time=SimpleNamespace(monotonic=lambda: 0, sleep=Mock(side_effect=StopLoop)),
                           logging=Mock())
                exec(code, env)
                with self.assertRaises(StopLoop):
                    env['reader']()
                worker.snapshot.assert_called_once()
