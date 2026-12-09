from datetime import datetime, timezone
import unittest

from attlog import AttlogRecord, decode_attlog, encode_attlog


class AttlogTest(unittest.TestCase):
    def test_roundtrip_preserves_layout_order_and_flags(self):
        raw = (b'          1234\t2026-11-13 07:30:00\t1\t0\t15\t0\r\n'
               b'           567\t2026-11-13 16:00:00\t1\t1\t3\t0\r\n')
        rows = decode_attlog(raw)
        self.assertEqual(rows[0].fields, ('1', '0', '15', '0'))
        self.assertEqual(rows[1].fields, ('1', '1', '3', '0'))
        self.assertEqual(encode_attlog(rows), raw)

    def test_preserves_whole_history_including_weekends(self):
        rows = [AttlogRecord('123', datetime(2026,11,day,7,30), ('1','0','15','0')) for day in (6,7,8,9)]
        self.assertEqual(decode_attlog(encode_attlog(rows)), rows)

    def test_rejects_malformed_rows_without_exposing_identifiers(self):
        raw = b'          1234\t2026-02-30 07:30:00\t1\t0\t15\t0\r\n'
        with self.assertRaises(ValueError) as error:
            decode_attlog(raw)
        self.assertNotIn('1234', str(error.exception))

    def test_rejects_timezone_guess_or_missing_fields(self):
        for row in [AttlogRecord('123', datetime(2026,11,13,tzinfo=timezone.utc), ('1','0','15','0')),
                    AttlogRecord('123', datetime(2026,11,13), ('1','0'))]:
            with self.assertRaises(ValueError):encode_attlog([row])

    def test_empty_history_is_empty_file(self):
        self.assertEqual(encode_attlog([]), b'')
        self.assertEqual(decode_attlog(b''), [])
