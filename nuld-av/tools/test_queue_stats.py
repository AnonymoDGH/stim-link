"""Host-only queue telemetry contracts; no sockets, devices or encoders."""
from argparse import ArgumentParser
from collections import deque
from threading import Lock
from unittest import TestCase, main
from unittest.mock import patch
import livesrv


class QueueStats(TestCase):
    def make_live(self, stats):
        live = livesrv.Live.__new__(livesrv.Live)
        live.units = deque(((1, b"V1", 1.0 if stats else None),
                            (0, b"A1", None),
                            (1, b"V2", 1.5 if stats else None)))
        live.cur, live.at, live.ended = b"", 0, False
        live.lock = Lock()
        live.header_started = True
        live.audio_wait = 1
        live.queue_age = deque(maxlen=512) if stats else None
        live.vgap, live.agap, live.vwait, live.flushed = deque(), deque(), 2, 0
        return live

    def test_stats_preserve_wire_and_do_not_sample_partial_or_audio(self):
        live = self.make_live(True)
        with patch.object(livesrv.time, "monotonic", return_value=2.0):
            self.assertEqual(live.read(1), b"V")
            self.assertEqual(list(live.queue_age), [1.0])
            self.assertEqual(live.read(4), b"1A1V")
            self.assertEqual(live.read(8), b"2")
        self.assertEqual(list(live.queue_age), [1.0, 0.5])
        self.assertEqual(live.vwait, 0)

    def test_disabled_stats_and_idle(self):
        live = self.make_live(False)
        self.assertEqual(live.read(8), b"V1A1V2")
        self.assertIsNone(live.read(8))
        live.ended = True
        self.assertEqual(live.read(8), b"")
        self.assertIsNone(live.queue_age)

    def test_interval_report_distinguishes_host_age(self):
        live = self.make_live(True)
        live.queue_age.extend([.004, .01, .02])
        with patch("builtins.print") as log:
            live.report_cadence()
        log.assert_called_once()
        self.assertIn("host only", log.call_args.args[0])
        self.assertIn("p50=10.0ms p95=20.0ms p99=20.0ms", log.call_args.args[0])
        self.assertFalse(live.queue_age)
        self.assertIsNone(livesrv.percentile_ms([], 95))

    def test_opt_in(self):
        ap = ArgumentParser()
        livesrv.add_args(ap)
        self.assertFalse(ap.parse_args([]).queue_stats)
        self.assertTrue(ap.parse_args(["--queue-stats"]).queue_stats)


if __name__ == "__main__":
    main()
