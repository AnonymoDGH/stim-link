"""Exercise the actual Live reader, FIFO and transport-facing read without hardware."""
from argparse import ArgumentParser
from collections import deque
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import struct
from threading import Lock
from types import SimpleNamespace
from unittest import TestCase, main, skipUnless
from unittest.mock import patch

import livesrv


def header(width=640):
    return f"psv 999999999 30 1 {width} 448\n".encode().ljust(64, b"\0")


def chunk(key, data):
    return struct.pack("<c3xI", key, len(data)) + data


def picture(kind, mark=0):
    return chunk(b"V", struct.pack("<IIHBBI", 0, 0, 0, kind, 0, mark)) + chunk(b"P", b"")


def audio(data):
    return chunk(b"A", data) + chunk(b"P", bytes(-len(data) % 16))


class Recovery(TestCase):
    def setUp(self):
        self.live = livesrv.Live.__new__(livesrv.Live)
        L = self.live
        L.units, L.vgap, L.agap = deque(), deque(), deque()
        L.cur, L.at, L.ended, L.closed = b"", 0, False, False
        L.lock, L.queue_age, L.alast = Lock(), None, None
        L.recovery = None
        L.header_started, L.stream_header = False, b""
        L.video_queue_frames = livesrv.BEHIND
        L.audio_max = L.audio_wait = L.audio_trimmed = 0
        L.made = L.most = L.vwait = L.flushed = L.dropped_video = L.dropped_audio = L.last = 0

    def capture(self, *streams, on_kill=None):
        L = self.live
        streams = deque(streams)
        L.closed = False

        def spawn():
            L.pack = SimpleNamespace(stdout=io.BytesIO(streams.popleft()))

        def kill():
            if on_kill:
                on_kill()
            if not streams:
                L.closed = True

        with patch.object(L, "spawn", spawn), patch.object(L, "kill", kill), \
                patch.object(livesrv.time, "sleep"), patch("builtins.print"):
            L.reader()

    def test_overrun_before_any_bytes_preserves_header_and_first_i(self):
        L = self.live
        h, i = header(), picture(1, 77)
        L.enqueue_audio(b"no header yet", 0)
        self.capture(h + picture(1) + picture(2) * livesrv.BEHIND,
                     h + picture(2) + i + picture(2, 99),
                     on_kill=lambda: L.enqueue_audio(b"audio", 1))
        self.assertEqual((L.flushed, L.dropped_video), (1, livesrv.BEHIND + 1))
        stream = L.read(17) + L.read(512)
        self.assertEqual(stream, h + i + picture(2, 99) + audio(b"audio"))
        self.assertEqual(len(stream) % 16, 0)

    def test_overrun_does_not_truncate_partially_served_video_or_reissue_header(self):
        L = self.live
        h, i = header(), picture(1, 44)
        L.enqueue_picture(h, i, 0)
        L.enqueue_audio(b"old", 0)
        wire = L.read(70)
        self.capture(h + picture(1) + picture(2) * livesrv.BEHIND,
                     h + picture(1, 88))
        self.assertEqual(L.dropped_audio, 1)
        self.assertEqual(wire + L.read(512), h + i + picture(1, 88))
        self.assertEqual(L.read(16), b"")

    def test_partial_audio_survives_flush_and_incompatible_restart_not_spliced(self):
        L = self.live
        h, i = header(), picture(1)
        L.enqueue_picture(h, i, 0)
        L.enqueue_audio(b"old", 0)
        wire = L.read(113)
        self.capture(h + i + picture(2) * livesrv.BEHIND,
                     header(1280) + picture(1, 99),
                     h + picture(1, 88))
        self.assertEqual(wire + L.read(512), h + i + audio(b"old") + picture(1, 88))

    def test_opt_in_keeps_only_newest_audio_without_reordering_video(self):
        L = self.live
        L.audio_max = 2
        h, i, p = header(), picture(1), picture(2)
        L.enqueue_picture(h, i, 0)
        L.enqueue_audio(b"drop", .01)
        L.enqueue_picture(h, p, .02)
        L.enqueue_audio(b"keep one", .021)
        L.enqueue_audio(b"keep two", .022)
        self.assertEqual((L.vwait, L.audio_wait, L.audio_trimmed), (2, 2, 1))
        with patch.object(livesrv.time, "monotonic", return_value=.03):
            self.assertEqual(L.read(512), h + i + p + audio(b"keep one") + audio(b"keep two"))
        self.assertEqual((L.vwait, L.audio_wait), (0, 0))

    def test_audio_age_only_applies_before_first_byte(self):
        L = self.live
        L.audio_max = 2
        h, i, a = header(), picture(1), audio(b"partial")
        L.enqueue_picture(h, i, 0)
        L.enqueue_audio(b"partial", .001)
        L.enqueue_audio(b"expire", .002)
        with patch.object(livesrv.time, "monotonic", return_value=.003):
            prefix = L.read(len(h + i) + 10)
        L.enqueue_audio(b"fresh", .50)
        with patch.object(livesrv.time, "monotonic", return_value=.51):
            self.assertEqual(prefix + L.read(512), h + i + a + audio(b"fresh"))
        self.assertEqual((L.audio_wait, L.audio_trimmed), (0, 1))

    def test_recovery_retains_fresh_audio_only_if_header_already_started(self):
        L = self.live
        L.audio_max = 4
        h, i = header(), picture(1, 90)
        L.enqueue_picture(h, i, 0)
        wire = L.read(17)
        L.enqueue_audio(b"fresh", .01)
        self.capture(h + picture(1) + picture(2) * livesrv.BEHIND, h + i)
        with patch.object(livesrv.time, "monotonic", return_value=.02):
            self.assertEqual(wire + L.read(512), h + i + audio(b"fresh") + i)
        self.assertEqual((L.audio_wait, L.dropped_audio), (0, 0))

        self.setUp()
        L = self.live
        L.audio_max = 4
        L.enqueue_picture(h, i, 0)
        L.enqueue_audio(b"must not get before first header", .01)
        self.capture(h + picture(1) + picture(2) * (livesrv.BEHIND - 1), h + i)
        self.assertEqual(L.read(512), h + i)
        self.assertEqual((L.audio_wait, L.dropped_audio), (0, 1))

    def test_cli_is_opt_in_with_a_hard_bound(self):
        parser = ArgumentParser()
        livesrv.add_args(parser)
        self.assertEqual(parser.parse_args([]).audio_queue_frames, 0)
        self.assertEqual(parser.parse_args([]).video_queue_frames, 20)
        self.assertEqual(parser.parse_args(["--video-queue-frames", "8"]).video_queue_frames, 8)
        with patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["--video-queue-frames", "3"])
        self.assertEqual(parser.parse_args(["--audio-queue-frames", "4"]).audio_queue_frames, 4)
        with patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["--audio-queue-frames", "100000"])

    def test_short_video_queue_preserves_partial_packet_and_restarts_on_i(self):
        L = self.live
        L.video_queue_frames = 4
        h, first, recovered = header(), picture(1, 41), picture(1, 42)
        L.enqueue_picture(h, first, 0)
        head = L.read(69)
        L.enqueue_audio(b"audio doesn't count toward video", 0)
        self.capture(h + first + picture(2) * 4, h + picture(2) + recovered)
        self.assertEqual((L.flushed, L.most, L.dropped_video, L.dropped_audio), (1, 5, 5, 1))
        self.assertEqual(head + L.read(512), h + first + recovered)

    def test_small_burst_below_custom_limit_has_no_restart(self):
        L = self.live
        L.video_queue_frames = 4
        h = header()
        self.capture(h + picture(1) + picture(2) * 3)
        self.assertEqual((L.flushed, L.vwait), (0, 4))
        self.assertEqual(L.read(512), h + picture(1) + picture(2) * 3)

    def test_recovery_timer_stops_only_when_a_restart_i_is_queued(self):
        L = self.live
        L.recovery = livesrv.RecoveryStats()
        L.video_queue_frames = 4
        h = header()
        # Initial I, four P overrun, discard a leading P after restart, accept I.
        with patch.object(livesrv.time, "monotonic", side_effect=[1, 1.04, 1.08, 1.12, 1.16, 1.41]):
            self.capture(h + picture(1) + picture(2) * 4, h + picture(2) + picture(1, 55))
        self.assertEqual(L.read(512), h + picture(1, 55))
        self.assertAlmostEqual(L.recovery.samples[0], .25)
        with patch("builtins.print") as log:
            L.report_recovery(final=True)
        self.assertIn("n=1 p50=250.0ms p95=250.0ms incomplete=0", log.call_args.args[0])

    def test_unfinished_attempt_is_not_a_zero_sample(self):
        L = self.live
        L.recovery = livesrv.RecoveryStats()
        L.recovery.start(0)
        L.recovery.start(1)
        self.assertEqual(L.recovery.since, 0)
        with patch("builtins.print") as log:
            L.report_recovery()
            L.report_recovery(final=True)
        log.assert_called_once()
        self.assertIn("n=0 p50=n/a p95=n/a incomplete=1", log.call_args.args[0])

    @skipUnless(shutil.which("ffmpeg") and shutil.which("gcc"), "needs ffmpeg and gcc")
    def test_live_reader_with_real_mpeg2_and_psvpack(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "psvpack"
            subprocess.run(["gcc", "-O2", "-o", exe, Path(__file__).with_name("psvpack.c")],
                           check=True, capture_output=True, timeout=20)
            mpeg = subprocess.check_output(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x48:rate=30",
                 "-frames:v", "6", "-c:v", "mpeg2video", "-bf", "0", "-g", "6", "-f", "mpeg2video", "-"],
                timeout=20)
            packed = subprocess.run([exe, "-", "-", "30", "1"], input=mpeg + bytes.fromhex("000001b7"),
                                    check=True, capture_output=True, timeout=20).stdout
        self.assertTrue(packed.startswith(b"psv 999999999 30 1 64 48"))
        self.assertEqual(packed[82], 1)
        self.capture(packed, packed)
        self.assertEqual(self.live.read(len(packed) * 2), packed + packed[64:])


if __name__ == "__main__":
    main()
