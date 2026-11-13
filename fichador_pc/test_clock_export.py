from datetime import datetime
import struct
import unittest

from clock_export import clock_time, decode_records
from attlog import encode_attlog


def stamp(year=2026, month=11, day=13, hour=7, minute=30, second=0):
    value = (((((year-2000)*12+month-1)*31+day-1)*24+hour)*60+minute)*60+second
    return struct.pack('<I', value)


class ClockExportTest(unittest.TestCase):
    def test_clock_timestamp_is_local_and_exact(self):
        self.assertEqual(clock_time(stamp()), datetime(2026,11,13,7,30))

    def test_sixteen_byte_format_retains_punch_verification_and_workcode(self):
        row=struct.pack('<I4sBB2sI',123,stamp(),15,1,b'\0\0',42)
        records=decode_records(struct.pack('<I',len(row))+row,1)
        self.assertEqual(records[0].fields,('1','1','15','42'))
        self.assertEqual(encode_attlog(records),b'           123\t2026-11-13 07:30:00\t1\t1\t15\t42\r\n')

    def test_forty_byte_format_preserves_real_user_identifier(self):
        row=struct.pack('<H24sB4sB8s',9,b'123',3,stamp(),0,b'\0'*8)
        records=decode_records(struct.pack('<I',40)+row,1)
        self.assertEqual(records[0].person_id,'123')
        self.assertEqual(records[0].fields,('1','0','3','0'))

    def test_unknown_nonzero_extra_fields_are_not_silently_discarded(self):
        row=struct.pack('<H24sB4sB8s',9,b'123',3,stamp(),0,b'\x01'+b'\0'*7)
        with self.assertRaises(ValueError):decode_records(struct.pack('<I',40)+row,1)

    def test_incomplete_or_changed_history_is_not_exported(self):
        for raw,count in [(b'',1),(struct.pack('<I',40)+b'\0'*39,1),(struct.pack('<I',16)+b'\0'*16,3)]:
            with self.assertRaises(ValueError):decode_records(raw,count)

    def test_empty_clock_is_distinct_from_failure(self):
        self.assertEqual(decode_records(struct.pack('<I',0),0),[])
