import struct
import unittest

from bench_gop import FPS, H, W, describe, parse_psv, transport_budget


def pic(kind):
    return (struct.pack("<4sI", b"V", 32) + struct.pack("<IIHBBI", 16, 0, 0, kind, 0, 0)
            + bytes(16) + b"P" + bytes(7))


class BenchTest(unittest.TestCase):
    def setUp(self):
        h = f"psv 999999999 {FPS} 1 {W} {H}\n".encode().ljust(64, b"\0")
        self.good = h + pic(1) + pic(2)

    def test_stream_parser(self):
        self.assertEqual(parse_psv(self.good, 2), [(1, 48), (2, 48)])
        for broken in (self.good[:-1], self.good[64:], self.good[:64] + pic(2) + pic(1),
                       self.good[:64] + pic(1) + pic(3)):
            with self.assertRaises(ValueError):
                parse_psv(broken, 2)
        with self.assertRaises(ValueError):
            parse_psv(self.good, 3)

    def test_keyframe_burst_hidden_in_overall_p95(self):
        rows = [(1, 100000)] + [(2, 5000)] * 29
        r = transport_budget(rows)
        self.assertEqual(r["all_bytes"]["p95"], 5000)
        self.assertEqual(r["i_bytes"]["p95"], 100000)
        self.assertAlmostEqual(r["peak_3_frames_mbps"], 8.8)
        self.assertEqual(r["i_positions"], [0])
        self.assertIsNone(describe([]))


if __name__ == "__main__":
    unittest.main()
