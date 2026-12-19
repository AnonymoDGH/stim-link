import contextlib
from collections import deque
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Lock
import unittest

import export_ab
import fastsrv
import livesrv

HERE = Path(__file__).resolve().parent


def actual_log():
    L = livesrv.Live.__new__(livesrv.Live)
    L.t0, L.made, L.starts, L.most, L.flushed = livesrv.time.monotonic(), 1800, 2, 20, 1
    L.vgap, L.agap, L.queue_age = deque(), deque(), deque([.010, .030])
    L.lock, L.vwait = Lock(), 8
    L.dropped_video, L.dropped_audio, L.audio_trimmed = 21, 4, 9
    L.kill = lambda: None
    L.recovery = livesrv.RecoveryStats()
    L.recovery.start(1)
    L.recovery.ready(1.2)
    L.audio, L.fps_thread, L.fps_text = False, None, None
    raw = io.StringIO()
    with contextlib.redirect_stdout(raw):
        print("host=PRIVATE-FOX; a game, local path and credentials should not get exported")
        L.report_cadence()
        L.queue_age.extend([.001] * 100)
        L.report_cadence()
        s = fastsrv._TransportStats()
        s.sent(0, .10, False)
        s.sent(0, .11, True)
        s.acked(0, .12)
        s.report("192.168.10.2", 0)
        s.sent(1, .20, False)
        s.acked(1, .21)
        s.report("192.168.10.2", 0)
        L.close()
    return raw.getvalue()


class ExportABTests(unittest.TestCase):
    def test_parses_actual_log_functions_without_pooling(self):
        result = export_ab.parse(actual_log().splitlines())
        s = result["summary"]
        self.assertEqual((s["queue_windows"], s["udp_windows"], s["session_summaries"]), (2, 2, 1))
        self.assertEqual(s["worst_queue_window_p95_ms"], 30)
        self.assertEqual(s["worst_udp_window_p95_ms"], 10)
        self.assertAlmostEqual(s["resent_share_of_video_sends"], 1 / 3)
        self.assertEqual(result["end"][0]["dropped_audio"], 4)
        self.assertIsNone(result["udp"][0]["p95_ms"])
        self.assertEqual(result["queue"][1]["n"], 100)
        self.assertTrue(result["warnings"])
        self.assertEqual(result["recovery"][0]["p95_ms"], 200.0)

    def test_multiple_or_helper_only_run_flagged(self):
        log = actual_log()
        self.assertIn("multiple sessions", export_ab.parse((log + log).splitlines())["warnings"][0])
        self.assertIsNone(export_ab.parse(["no samples"])["summary"]["worst_queue_window_p95_ms"])

    def test_cli_boms_csv_and_private_data_stripped(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = (Path(d) / n for n in ("session-private-a", "session-private-b"))
            for f, enc in ((a, "utf-16"), (b, "utf-8-sig")):
                f.write_bytes(actual_log().replace("\n", "\r\n").encode(enc))
            cmd = [sys.executable, str(HERE / "export_ab.py"), str(a), str(b)]
            js = subprocess.run(cmd, check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(js.stdout)["schema"], 1)
            csv = subprocess.run(cmd + ["--csv"], check=True, text=True, capture_output=True)
            self.assertIn("baseline,queue,1,2,", csv.stdout)
            for out in (js.stdout, js.stderr, csv.stdout, csv.stderr):
                for private in ("192.168", "PRIVATE-FOX", "session-private-a"):
                    self.assertNotIn(private, out)
            b.write_text(actual_log().replace("pictures in 0 s", "pictures in 60 s"))
            js = subprocess.run(cmd, check=True, text=True, capture_output=True)
            self.assertTrue(json.loads(js.stdout)["comparison_warnings"])
            b.write_text("no metrics")
            missing = subprocess.run(cmd, text=True, capture_output=True)
            self.assertEqual(missing.returncode, 2)
            self.assertFalse(missing.stdout)


if __name__ == "__main__":
    unittest.main()
