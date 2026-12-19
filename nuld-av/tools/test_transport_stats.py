import argparse
import contextlib
import io
import struct
import unittest

import fastsrv
import livesrv


class Socket:
    def __init__(self):
        self.wire = []
        self.fail = False

    def sendto(self, data, addr):
        if self.fail:
            raise OSError("would block")
        self.wire.append(data)


class TransportStatsTest(unittest.TestCase):
    def run_trace(self, enabled):
        src = iter((b"A" * fastsrv.PAY, b"B" * 16, b""))
        client = fastsrv._Client(("127.0.0.1", 9020), 400000, lambda _: next(src), 0, enabled)
        sock = Socket()
        sock.fail = True
        self.assertFalse(client.pump(sock, .001))
        if enabled:
            self.assertFalse(client.stats.counts)
        sock.fail = False
        client.pump(sock, .012)
        self.assertEqual(client.high, 3)
        client.feedback(4, 0, 1, .018)   # beyond high: ignored
        client.feedback(1, 32, 1, .020)  # one ACK + a gap for sequence 1
        client.pump(sock, .024)
        client.feedback(3, 32, 0, .035)
        self.assertEqual(client.taken, fastsrv.PAY + 16)
        self.assertEqual(client.base, 3)
        return client, sock.wire

    def test_same_wire_and_counters(self):
        c, wire = self.run_trace(True)
        disabled, baseline = self.run_trace(False)
        self.assertIsNone(disabled.stats)
        self.assertEqual(wire, baseline)
        self.assertEqual([struct.unpack_from("<I", p, 2)[0] for p in wire], [0, 1, 2, 1, 2])
        self.assertEqual(dict(c.stats.counts), dict(new=2, acked=2, timed=1, gap=1, resent=1))
        self.assertAlmostEqual(c.stats.samples[0], .008)
        self.assertFalse(c.stats.first)

    def test_timeout_distinguished_from_gap(self):
        c = fastsrv._Client(("127.0.0.1", 9020), 400000, lambda _: b"x", 0, True)
        sock = Socket()
        c.window = 1
        c.pump(sock, .012)
        c.pump(sock, .120)
        self.assertEqual(c.stats.counts["timeout"], 1)
        self.assertEqual(c.stats.counts["resent"], 1)
        self.assertEqual(c.stats.counts["gap"], 0)

    def test_bounded_and_report(self):
        stats = fastsrv._TransportStats()
        for i in range(900):
            stats.sent(i, i, False)
            stats.acked(i, i + .010)
        self.assertEqual(len(stats.samples), 512)
        stats.sent(900, 900, False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            stats.report("127.0.0.1", 1)
            stats.report("127.0.0.1", 1)
        self.assertIn("ACK age p50=10.0ms p95=10.0ms samples=512/900", out.getvalue())
        self.assertIn("ACK age p50=n/a p95=n/a samples=0/0", out.getvalue())
        stats.acked(900, 900.012)
        self.assertEqual(len(stats.samples), 1)

    def test_opt_in(self):
        parser = argparse.ArgumentParser()
        livesrv.add_args(parser)
        self.assertFalse(parser.parse_args([]).transport_stats)
        self.assertTrue(parser.parse_args(["--transport-stats"]).transport_stats)


if __name__ == "__main__":
    unittest.main()
