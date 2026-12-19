"""Offline tests for --check-video: no screen reads, sockets or drivers."""
import contextlib
import importlib.util
import io
import shutil
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SERVER = Path(__file__).with_name("link.py")
TOOLS = SERVER.resolve().parents[2] / "nuld-av" / "tools"
sys.path.insert(0, str(TOOLS))
import livesrv
import fastsrv

spec = importlib.util.spec_from_file_location("stim_link_host", SERVER)
link = importlib.util.module_from_spec(spec)
spec.loader.exec_module(link)

SEQUENCE = bytes.fromhex("00 00 01 b3")
PICTURE = bytes.fromhex("00 00 01 00")


def result(code=0, stdout=SEQUENCE + b"size" + PICTURE + b"data", stderr=b""):
    return subprocess.CompletedProcess(["ffmpeg"], code, stdout, stderr)


class Probe(unittest.TestCase):
    def test_probe_uses_real_gpu_path_and_one_frame(self):
        opts = SimpleNamespace(fps=30, rate=12_000_000, grab="ddagrab",
                               encoder="mpeg2_qsv", picture="balanced")
        cmd = livesrv.capture_command(opts, (1280, 720))
        with patch.object(livesrv.subprocess, "run", return_value=result()) as run:
            livesrv.check_capture(opts, (1280, 720))
        probe, = run.call_args.args
        self.assertEqual(probe, [cmd[0], "-nostdin", *cmd[1:-3],
                                 "-frames:v", "1", *cmd[-3:]])
        self.assertIn("mpeg2_qsv", probe)
        self.assertIn("-init_hw_device", probe)
        self.assertIn("hwmap", probe[probe.index("-filter_complex")+1])
        self.assertEqual(run.call_args.kwargs, {"capture_output": True, "timeout": 12})

    def test_ddagrab_software_and_gdi_crop_commands(self):
        opts = SimpleNamespace(fps=25, rate=6_000_000, grab="ddagrab", encoder="mpeg2video")
        cmd = livesrv.capture_command(opts, (640, 512))
        self.assertIn("ddagrab=framerate=25:draw_mouse=1", cmd)
        self.assertTrue(cmd[cmd.index("-vf")+1].startswith("hwdownload,format=bgra,"))
        opts.grab, opts.title, opts.region = "gdigrab", "A game", "-12,0,100x200"
        cmd = livesrv.capture_command(opts, (640, 512))
        self.assertIn("title=A game", cmd)
        self.assertEqual(cmd[cmd.index("-offset_x")+1], "-12")
        self.assertEqual(cmd[cmd.index("-video_size")+1], "100x200")

    def test_missing_program_timeout_cannot_start(self):
        opts = SimpleNamespace(fps=30, rate=12_000_000)
        errors = [
            (FileNotFoundError("ffmpeg"), "not on PATH"),
            (subprocess.TimeoutExpired("ffmpeg", 12), "within 12 s"),
            (PermissionError("denied"), "could not start FFmpeg"),
        ]
        for error, message in errors:
            with self.subTest(message=message), patch.object(livesrv.subprocess, "run", side_effect=error), \
                    self.assertRaisesRegex(RuntimeError, message):
                livesrv.check_capture(opts, (1280, 720))

    def test_failure_reports_stderr_or_exit_and_rejects_empty_stream(self):
        opts = SimpleNamespace(fps=30, rate=12_000_000)
        failures = [(result(1, stderr=b"Display unavailable"), "Display unavailable"),
                    (result(2), "code 2"),
                    (result(stdout=b""), "without a complete"),
                    (result(stdout=SEQUENCE), "without a complete")]
        for output, message in failures:
            with self.subTest(message=message), patch.object(livesrv.subprocess, "run", return_value=output), \
                    self.assertRaisesRegex(RuntimeError, message):
                livesrv.check_capture(opts, (1280, 720))

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_real_ffmpeg_with_synthetic_frames_only(self):
        opts = SimpleNamespace(fps=25, rate=2_000_000)
        # Exercise the real one-frame encoder and start-code checks without a desktop.
        cmd = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=64x48:rate=25",
               "-c:v", "mpeg2video", "-bf", "0", "-f", "mpeg2video", "-"]
        with patch.object(livesrv, "capture_command", return_value=cmd):
            livesrv.check_capture(opts, (640, 512))

    def run_cli(self, argv, error=None):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["link.py", *argv]), \
                patch.object(sys, "path", sys.path.copy()), \
                patch.object(livesrv, "check_capture", side_effect=error) as probe, \
                patch.object(link, "serve") as tcp, patch.object(fastsrv, "serve") as udp, \
                patch.object(link.threading, "Thread") as thread, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if error is None:
                link.main()
            else:
                with self.assertRaises(SystemExit) as failure:
                    link.main()
                self.assertEqual(failure.exception.code, 1)
            tcp.assert_not_called()
            udp.assert_not_called()
            thread.assert_not_called()
        options, size = probe.call_args.args
        return options, size, out.getvalue(), err.getvalue()

    def test_cli_defaults_and_fps_for_pal(self):
        opts, size, out, _ = self.run_cli(["--check-video"])
        self.assertEqual((opts.grab, opts.encoder, opts.fps, size),
                         ("ddagrab", "mpeg2_qsv", 30, (1280, 720)))
        self.assertIn("No PS2 connection or audio tested", out)
        opts, size, _, _ = self.run_cli(["--check-video", "640x512", "--picture", "smooth", "--title", "Game"])
        self.assertEqual((opts.grab, opts.picture, opts.fps, size),
                         ("gdigrab", "smooth", 25, (640, 512)))

    def test_cli_failure_suggests_cpu_without_retrying(self):
        _, _, _, err = self.run_cli(["--check-video"], RuntimeError("driver unavailable"))
        self.assertIn("driver unavailable", err)
        self.assertIn("--grab gdigrab --encoder mpeg2video", err)
        _, _, _, err = self.run_cli(["--check-video", "--grab", "gdigrab", "--encoder", "mpeg2video"],
                                    RuntimeError("no visible window"))
        self.assertIn("no visible window", err)
        self.assertNotIn("Try --grab", err)


if __name__ == "__main__":
    unittest.main()
