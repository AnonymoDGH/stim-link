"""Headless packer preflight regression tests (no desktop, sockets or PS2)."""

from pathlib import Path
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import check_packer as probe

TOOLS = Path(__file__).resolve().parent
LINK = TOOLS.parents[1] / "link" / "server" / "link.py"
PACKER = "psvpack.exe" if os.name == "nt" else "psvpack"
NATIVE = os.environ.get("STIM_TEST_NATIVE_PACKER")


def unit(kind):
    side, ipu = bytes(16), bytes(32)
    body = struct.pack("<IIHBBI", len(ipu), len(side), 1, kind, 0, 1) + side + ipu
    return struct.pack("<4sI", b"V", len(body)) + body + b"P" + bytes(7)


GOOD = probe.PREAMBLE + unit(1) + unit(2) * (probe.FRAMES - 1)
MPEG = probe.SEQ_START + b"fixture"


class PackerCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="stim packer test ")
        self.addCleanup(self.tmp.cleanup)
        self.tools = Path(self.tmp.name) / "tools"
        self.tools.mkdir()

    def test_valid_framing(self):
        self.assertEqual(probe.picture_types(GOOD), [1] + [2] * (probe.FRAMES - 1))

    def test_rejects_bad_header_lengths_padding_types_and_extra_bytes(self):
        payload = 64 + probe.CHUNK.size
        broken = [
            (GOOD[1:], "stream header"),
            (GOOD[:-1], "video chunk or length"),
            (GOOD[:68] + b"\x01" + GOOD[69:], "video chunk or length"),
            (GOOD[:payload] + b"\x11" + GOOD[payload + 1:], "picture lengths"),
            (GOOD[:payload + 10] + b"\x02" + GOOD[payload + 11:], "first must be I"),
            (GOOD[:64 + len(unit(1)) - 8] + b"X"
             + GOOD[65 + len(unit(1)) - 8:], "padding"),
            (probe.PREAMBLE + unit(1) * probe.FRAMES, "did not observe a P"),
            (GOOD + b"\0", "unexpected data after"),
        ]
        for data, message in broken:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                probe.picture_types(data)

    def test_missing_packer_fails_before_starting_ffmpeg(self):
        with patch.object(probe.subprocess, "run") as run, self.assertRaisesRegex(RuntimeError, "is missing"):
            probe.check_packer(self.tools)
        run.assert_not_called()

    def test_uses_exact_local_packer_and_supplies_one_sequence_end(self):
        packer = self.tools / PACKER
        packer.touch()
        for mpeg in (MPEG, MPEG + probe.SEQ_END):
            with patch.object(probe.subprocess, "run", side_effect=(
                subprocess.CompletedProcess([], 0, mpeg, b""),
                subprocess.CompletedProcess([], 0, GOOD, b""),
            )) as run:
                types, size = probe.check_packer(self.tools)
            self.assertEqual((len(types), size), (probe.FRAMES, len(GOOD)))
            encode, pack = run.call_args_list
            self.assertEqual(encode.args[0][0], "ffmpeg")
            self.assertIn("lavfi", encode.args[0])
            self.assertIn("mpeg2video", encode.args[0])
            self.assertEqual(pack.args[0], [str(packer.resolve()), "-", "-", "30", "1"])
            self.assertEqual(pack.kwargs, {"input": MPEG + probe.SEQ_END, "capture_output": True,
                                           "timeout": probe.TIMEOUT})

    def test_separate_missing_program_timeout_failed_exit_and_invalid_output(self):
        (self.tools / PACKER).touch()
        good_mpeg = subprocess.CompletedProcess([], 0, MPEG, b"")
        for outcomes, message in (
            ([FileNotFoundError("ffmpeg")], "FFmpeg is not on PATH"),
            ([subprocess.TimeoutExpired("ffmpeg", 12)], "FFmpeg did not finish"),
            ([subprocess.CompletedProcess([], 0, b"", b"")], "synthetic MPEG-2 sequence"),
            ([good_mpeg, subprocess.TimeoutExpired(PACKER, 12)], "psvpack.* did not finish"),
            ([good_mpeg, subprocess.CompletedProcess([], 7, b"", b"missing decoder\r\n")],
             "exit code 7.*missing decoder"),
            ([good_mpeg, subprocess.CompletedProcess([], 0, b"garbage", b"")], "PS2V stream header"),
        ):
            with self.subTest(message=message), patch.object(probe.subprocess, "run", side_effect=outcomes):
                with self.assertRaisesRegex((RuntimeError, ValueError), message):
                    probe.check_packer(self.tools)

    def test_entry_point_missing_packer_and_exclusive_preflights(self):
        shutil.copy2(TOOLS / "check_packer.py", self.tools)
        cmd = [sys.executable, "-B", str(LINK), "--nuldav", str(self.tools.parent), "--check-packer"]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"{PACKER} is missing", result.stderr)
        conflict = subprocess.run(cmd + ["--check-video"], capture_output=True, text=True, timeout=8)
        self.assertEqual(conflict.returncode, 2, conflict.stderr)

    @unittest.skipUnless(shutil.which("ffmpeg") and (NATIVE or shutil.which("gcc")),
                         "requires FFmpeg and GCC or STIM_TEST_NATIVE_PACKER")
    def test_real_entry_point_feeds_native_packer_without_capture(self):
        shutil.copy2(TOOLS / "check_packer.py", self.tools)
        if NATIVE:
            shutil.copy2(NATIVE, self.tools / PACKER)
        else:
            subprocess.run(["gcc", "-O2", "-o", str(self.tools / PACKER), str(TOOLS / "psvpack.c")],
                           check=True, capture_output=True, timeout=20)
        result = subprocess.run([sys.executable, "-B", str(LINK), "--nuldav", str(self.tools.parent),
                                 "--check-packer", "--client", "192.168.10.2"],
                                cwd=self.tmp.name, check=True, capture_output=True, text=True, timeout=30)
        self.assertIn("packer preflight OK: 6 synthetic PS2V pictures (1 I / 5 P", result.stdout)
        self.assertIn("No desktop capture, audio or PS2 connection tested.", result.stdout)
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
