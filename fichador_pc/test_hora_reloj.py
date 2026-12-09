from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path

from hora_reloj import ajustar, comprobar_ntp, zona_correcta

BASE = datetime(2026, 12, 9, 10, 0, 0)


class FakeClock:
    def __init__(self, offset, follows=True):
        self.offset, self.follows, self.set_calls = timedelta(seconds=offset), follows, []

    def get_time(self):
        return BASE + self.offset

    def set_time(self, value):
        self.set_calls.append(value)
        if self.follows:
            self.offset = value - BASE


def run(clock, **kw):
    kw.setdefault('ntp', lambda: ('time.windows.com', 0.2))
    kw.setdefault('zona', lambda: True)
    return ajustar(clock, now=lambda: BASE, sleep=lambda s: None, **kw)


class AjusteTest(unittest.TestCase):
    def test_small_difference_is_left_alone(self):
        clock = FakeClock(29)
        self.assertIn('correcta', run(clock))
        self.assertEqual(clock.set_calls, [])

    def test_large_difference_is_corrected_and_confirmed(self):
        clock = FakeClock(-45)
        self.assertIn('corregida', run(clock))
        self.assertEqual(clock.set_calls, [BASE])

    def test_unconfirmed_adjustment_is_an_error(self):
        clock = FakeClock(45, follows=False)
        with self.assertRaisesRegex(RuntimeError, 'no confirmó'):
            run(clock)

    def test_wrong_timezone_or_unverified_pc_time_never_touches_clock(self):
        clock = FakeClock(300)
        with self.assertRaisesRegex(RuntimeError, 'UTC-3'):
            run(clock, zona=lambda: False)
        def fails():
            raise RuntimeError('No se pudo verificar la hora de la PC')
        with self.assertRaises(RuntimeError):
            run(clock, ntp=fails)
        self.assertEqual(clock.set_calls, [])

    def test_ntp_rejects_pc_far_off_and_tries_next_server(self):
        answers = {'time.windows.com': (500.0, 0.1), 'time.cloudflare.com': (1.5, 0.1)}
        def query(server):
            if server not in answers:
                raise OSError('sin respuesta')
            return answers[server]
        self.assertEqual(comprobar_ntp(query), ('time.cloudflare.com', 1.5))
        with self.assertRaisesRegex(RuntimeError, 'No se pudo verificar'):
            comprobar_ntp(lambda server: (999.0, 0.1))

    def test_timezone_check(self):
        self.assertTrue(zona_correcta(datetime(2026, 12, 9, tzinfo=timezone(timedelta(hours=-3)))))
        self.assertFalse(zona_correcta(datetime(2026, 12, 9, tzinfo=timezone.utc)))


class AgenteHoraTest(unittest.TestCase):
    def setUp(self):
        from agente import Agent
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name); (root / 'privado').mkdir(); (root / 'estado').mkdir()
        self.clock = [0.0]
        self.calls = []
        def adjust(device):
            self.calls.append(device)
            if self.fail:
                raise RuntimeError('El reloj no confirmó el ajuste; diferencia restante 45.0 s.')
            return 'Hora del reloj correcta'
        self.fail = False
        self.agent = Agent(root, {}, '', clock_factory=lambda: None, monotonic=lambda: self.clock[0], adjust_time=adjust)
        self.addCleanup(self.agent.db.close)

    def test_checks_at_start_then_every_five_minutes(self):
        self.agent.check_time('reloj')
        self.agent.check_time('reloj')
        self.assertEqual(len(self.calls), 1)
        self.clock[0] = 299
        self.agent.check_time('reloj')
        self.assertEqual(len(self.calls), 1)
        self.clock[0] = 301
        self.agent.check_time('reloj')
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.agent.status['time_error'], '')

    def test_failure_is_reported_and_retried_in_five_minutes(self):
        self.fail = True
        self.agent.check_time('reloj')
        self.assertIn('no confirmó', self.agent.status['time_error'])
        self.clock[0] = 299; self.agent.check_time('reloj')
        self.assertEqual(len(self.calls), 1)
        self.clock[0] = 301; self.agent.check_time('reloj')
        self.assertEqual(len(self.calls), 2)

    def test_disabled_without_adjuster(self):
        self.agent.adjust_time = None
        self.agent.check_time('reloj')
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
