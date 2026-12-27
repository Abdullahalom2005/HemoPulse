"""Run with python -B tests/test_uart_completeness.py. No builds required."""
import binascii
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'dashboard'))
import uart_decoder as uart


def wire(*payloads):
    data = bytearray()
    for seq, payload in enumerate(payloads):
        raw = f'{seq},{payload}'.encode('ascii')
        data.extend(raw + b'*%04X\n' % binascii.crc_hqx(raw, 65535))
    return bytes(data)


RBC = 'E,1,1,98,5898240,1,1,1,1'
PLT = 'E,2,2,96,655360,1,1,1,1'
S = 'S,0,1,0,2,0,1,1,1,5898240,0,655360'
P = 'P,1'
H0, H1 = 'H,0,90,1', 'H,1,10,1'
OK = (RBC, PLT, S, P, H0, H1)
F = 'F,16384,1,0'


class StreamTests(unittest.TestCase):
    def test_summary_fixture_is_not_a_complete_replay(self):
        data = wire('S,3104,0,0,5,1,3,1,5,5898240,728177,655360',
                    P, 'H,0,80,1', 'H,0,100,1', H1)
        self.assertEqual(len(uart.decode_frames(data)), 5)
        with self.assertRaises(ValueError):
            uart.decode(data)
        with self.assertRaises(ValueError):
            uart.decode_frames(data.replace(b'3104', b'3105'))

    def test_complete(self):
        for data in (wire(*OK), wire(*OK).replace(b'\n', b'\r\n')):
            self.assertEqual(uart.decode(data)[-1], ['H', 1, 10, 1])

    def test_all_frame_cuts(self):
        for i in range(len(OK)):
            with self.subTest(cut=i), self.assertRaises(ValueError):
                uart.decode(wire(*OK[:i]))

    def test_count_only_and_empty(self):
        self.assertEqual(len(uart.decode(wire('S,0,0,0,0,0,0,0,0,0,0,0', 'P,0'))), 2)
        data = wire(RBC.replace(',98,', ',50,'), PLT,
                    S.replace('S,0,', 'S,3072,').replace('5898240', '0'), P, H1)
        self.assertEqual(len(uart.decode(data)), 5)

    def test_giant_platelet(self):
        data = wire(RBC, 'E,2,5,85,1638400,1,1,1,1',
                    S.replace('655360', '1638400'), P, H0, 'H,1,25,1')
        self.assertEqual(uart.decode(data)[-1], ['H', 1, 25, 1])

    def test_bad_suffix_with_valid_crcs(self):
        for suffix in ((P, H1), (P, H1, H0), (P, H0, H1, H1), (P, P, H0, H1),
                       (P, H0, 'H,1,11,1'), (P, H0, 'H,1,10,2'), (H0, H1),
                       (P, H0, H1, RBC), (P, H0, H1, S)):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                uart.decode(wire(RBC, PLT, S, *suffix))

    def test_bad_totals(self):
        for summary in (S.replace(',2,', ',3,'), S.replace(',1,1,1,', ',2,1,1,')):
            with self.assertRaises(ValueError):
                uart.decode(wire(RBC, PLT, summary, P, H0, H1))

    def test_fault(self):
        for events in ((), (RBC,)):
            self.assertEqual(uart.decode(wire(*events, F))[-1][0], 'F')
        for frames in ((P, F), (F, P), (F, H0), (F, F), (F, RBC), (*OK, F)):
            with self.assertRaises(ValueError):
                uart.decode(wire(*frames))

    def test_crc_and_sequence(self):
        data = wire(*OK)
        for invalid in (data[:-2], data.replace(b'98', b'97', 1),
                        data.split(b'\n', 1)[1]):
            with self.assertRaises(ValueError):
                uart.decode(invalid)

    def test_dashboard_rejects_before_saving(self):
        result = subprocess.CompletedProcess([], 0, wire(*OK[:-1]))
        with patch.object(uart.subprocess, 'run', return_value=result), \
                patch.object(Path, 'write_bytes') as save:
            with self.assertRaises(ValueError):
                uart.run_replay('integrated')
            save.assert_not_called()


def firmware_checks():
    """Run after build.py verify. Keep generated input and UART logs isolated."""
    import os
    from tempfile import TemporaryDirectory
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'simulation'))
    from generate import generate

    modes = ['host', 'integrated', 'integrated_fast']
    if sys.platform == 'win32':
        modes.append('rtos')
    complete = cuts = faults = 0
    original = Path.cwd()
    with TemporaryDirectory() as tmp:
        try:
            os.chdir(tmp)
            Path('build').mkdir()
            for case in 'normal mixed micro macro wide low clog compound drift fault burst'.split():
                generate(case, 2, 44)
                for mode in modes:
                    rows, _ = uart.run_replay(mode)
                    data = Path('build', mode + '.uart').read_bytes()
                    lines = data.splitlines(keepends=True)
                    i = next(j for j, row in enumerate(rows) if row[0] in ('S', 'F'))
                    fault = case == 'fault'
                    if rows[i][0] != ('F' if fault else 'S') or uart.decode(data) != rows:
                        raise AssertionError((case, mode, rows[i]))
                    complete += 1
                    for cut in ([-1] if fault else [i+1, i+2, -1]):
                        try:
                            uart.decode(b''.join(lines[:cut]))
                        except ValueError:
                            if fault:
                                faults += 1
                            else:
                                cuts += 1
                        else:
                            raise AssertionError((case, mode, cut, 'truncation accepted'))
        finally:
            os.chdir(original)
    print('Complete streams accepted', complete, 'truncations rejected', cuts,
          'missing fault trailers rejected', faults, 'modes', modes)


if __name__ == '__main__':
    if sys.argv[1:] == ['--firmware']:
        firmware_checks()
    else:
        unittest.main()
