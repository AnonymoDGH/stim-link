"""Offline: python -B nuld-av/tools/test_picture.py -v (set STIM_TEST_QSV=1 for Intel on Windows).
No screen capture or sockets. FFmpeg and the local psvpack are required for integration checks.
PSNR/SSIM compare the decoded MPEG-2 against a common uncompressed spline resize, including
fine grid lines, moving shapes and RGB patches. The reported rate is the actual PSV video payload.
"""
import argparse
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import livesrv

PACK = (Path(os.environ["STIM_TEST_NATIVE_PACKER"]).resolve() if os.environ.get("STIM_TEST_NATIVE_PACKER")
        else Path(__file__).with_name("psvpack.exe" if os.name == "nt" else "psvpack"))
QSV = os.environ.get("STIM_TEST_QSV") == "1"
PATTERN = ("testsrc2=size=1280x720:rate=30,drawgrid=w=37:h=41:t=2:color=white@0.45,format=bgra," +
           ",".join(f"drawbox={i * 256}:0:256:96:{c}:t=fill"
                    for i, c in enumerate(("black", "white", "red", "lime", "blue"))))


def run(cmd, data=None):
    result = subprocess.run(cmd, input=data, capture_output=True, timeout=90)
    log = result.stderr.decode(errors="replace")
    if result.returncode:
        raise AssertionError(f"{cmd[0]} failed: {log[-2000:]}")
    return result.stdout, log


class Options(unittest.TestCase):
    def test_legacy_and_limits(self):
        ap = argparse.ArgumentParser()
        livesrv.add_args(ap)
        a = ap.parse_args([])
        self.assertEqual((a.picture, a.fps), ("balanced", 30))
        self.assertEqual(livesrv.video_options(a, (640, 448), False),
                         livesrv.video_options(SimpleNamespace(fps=30, rate="12M"), (640, 448), False))
        for rate, sd, hd in (("16.5M", 5500000, 16000000), ("12", 5500000, 12000000),
                             ("4500k", 4500000, 4500000)):
            a = ap.parse_args(["--rate", rate])
            self.assertEqual((livesrv.video_rate(a, 640), livesrv.video_rate(a, 1280)), (sd, hd))
        for rate in ("0", "nan", "-1M", "xx"):
            with self.assertRaises(argparse.ArgumentTypeError):
                livesrv.parse_rate(rate)

    def test_timing_and_limits(self):
        for hz in (50,60):
            a = SimpleNamespace(fps=hz, rate="12M", encoder="mpeg2_qsv", grab="ddagrab",
                                picture="smooth", interpolate=True, boost=True)
            gpu, vf, enc = livesrv.video_options(a,(640,512 if hz==50 else 448),False)
            self.assertFalse(gpu)
            self.assertIn(f"framerate=fps={hz}:scene=7:flags=scd",vf)
            self.assertEqual(livesrv.capture_fps(a),hz//2)
            self.assertEqual(enc[enc.index("-maxrate")+1],"6200000")
            with self.assertRaises(ValueError):
                livesrv.video_options(a,(1280,720),False)
            a.interpolate=False
            self.assertEqual(livesrv.capture_fps(a),hz)
            self.assertTrue(livesrv.video_options(a,(640,448),False)[0])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_triple_and_selective_modes(self):
        w,h=64,48
        def luma(values,in_fps,out_fps,**kw):
            raw=b"".join(bytes([v])*(w*h)+bytes([128])*(w*h//2) for v in values)
            a=SimpleNamespace(fps=out_fps,rate="5M",interpolate=True,**kw)
            _,vf,_=livesrv.video_options(a,(640,448),False)
            self.assertEqual(livesrv.capture_fps(a),in_fps)
            out,_=run(["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","yuv420p","-s","64x48", "-r",str(in_fps),
                       "-i","-","-vf","framerate="+vf.split(",framerate=")[-1],"-f","rawvideo","-"],raw)
            return list(out[::w*h*3//2])
        triple=luma([60,72,84,96,180,192,204,216],20,60,interp_step=3,scene=7)
        self.assertGreaterEqual(len(triple),18)
        self.assertTrue(all(v in triple for v in (76,80,92)))
        self.assertFalse(any(97<=v<=179 for v in triple), triple)
        flash=[100,116,108,124,200,216,208,224]
        normal=luma(flash,30,60)
        selective=luma(flash,30,60,scene=3)
        self.assertTrue(all(v in normal for v in (112,212)))
        self.assertFalse(any(v in selective for v in (112,212)), selective)
        a=SimpleNamespace(fps=60,rate="5M",interpolate=True,interp_step=3)
        self.assertEqual(livesrv.capture_fps(a),20)
        for bad in (dict(fps=50,interp_step=3),dict(fps=60,interp_step=4),dict(fps=60,scene=0)):
            opts=dict(rate="5M",interpolate=True,**bad)
            with self.assertRaises(ValueError):
                livesrv.video_options(SimpleNamespace(**opts),(640,448),False)

    def test_temporal_midpoint(self):
        # Small brightness steps, then a hard scene change. Verify actual interpolated
        # samples between frames and the absence of an artificial grey cross-fade at the cut.
        w,h=64,48
        values=[64,70,76,82,192,198,204,210]
        raw=b"".join(bytes([v])*(w*h)+bytes([128])*(w*h//2) for v in values)
        a=SimpleNamespace(fps=60,rate="5M",interpolate=True)
        _,vf,_=livesrv.video_options(a,(640,448),False)
        blend=vf.split(",framerate=")[-1]
        out,_=run(["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","yuv420p","-s","64x48","-r","30",
                   "-i","-","-vf","framerate="+blend,"-f","rawvideo","-"],raw)
        samples=list(out[::w*h*3//2])
        self.assertGreaterEqual(len(samples),14)
        self.assertIn(67,samples)
        self.assertFalse(any(85 < v < 190 for v in samples),samples)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_fps_overlay(self):
        with tempfile.TemporaryDirectory() as folder:
            text = Path(folder)/"fps counter.txt"
            text.write_text("60.0 FPS  +30.0 gen",encoding="ascii")
            a=SimpleNamespace(fps=60,rate="12M",encoder="mpeg2_qsv",grab="ddagrab",picture="balanced",
                              interpolate=True,interp_step=3,overlay=True,fps_text=str(text))
            self.assertEqual(livesrv.overlay_label(a),"60.0 FPS  +40.0 gen")
            gpu,vf,enc=livesrv.video_options(a,(640,448),False)
            self.assertFalse(gpu)
            self.assertLess(vf.index("framerate="),vf.index("drawtext="))
            self.assertIn("x=w-tw-24:y=24",vf)
            # Verify the actual filter parses the Windows path and bundled font.
            probe=subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                                  "testsrc2=size=1280x720:rate=30,format=bgra","-vf",vf,
                                  "-frames:v","1","-f","null","-"],capture_output=True,timeout=30)
            self.assertEqual(probe.returncode,0,probe.stderr.decode(errors="replace"))
            self.assertFalse(probe.stderr.strip())
        # HD smooth otherwise uses zero-copy QSV VPP; the overlay must force the readable path.
        with tempfile.TemporaryDirectory() as folder:
            text=Path(folder)/"fps.txt"; text.write_text("30.0 FPS  +0.0 gen")
            a=SimpleNamespace(fps=30,rate="12M",encoder="mpeg2_qsv",grab="ddagrab",picture="smooth",
                              overlay=True,fps_text=str(text))
            gpu,vf,enc=livesrv.video_options(a,(1280,720),False)
            self.assertFalse(gpu); self.assertIn("drawtext=",vf)

    def test_experimental_gop(self):
        ap = argparse.ArgumentParser()
        livesrv.add_args(ap)
        for codec in ("mpeg2video", "mpeg2_qsv"):
            for fps, value, expected in ((24, None, 240), (25, None, 250), (30, None, 300),
                                         (25, "0.5", 13), (30, "0.25", 8), (30, "1", 30)):
                args = ["--encoder", codec, "--fps", str(fps)]
                if value is not None:
                    args.extend(("--gop-seconds", value))
                a = ap.parse_args(args)
                _, _, enc = livesrv.video_options(a, (640, 448), False)
                self.assertEqual(enc[enc.index("-g") + 1], str(expected))
                self.assertEqual(enc[enc.index("-bf") + 1], "0")
        a = ap.parse_args(["--gop-seconds", "0.5"])
        a.fps, a.interpolate, a.interp_step = 60, True, 3
        _, _, enc = livesrv.video_options(a, (640, 448), False)
        self.assertEqual(livesrv.capture_fps(a), 20)
        self.assertEqual(enc[enc.index("-g") + 1], "30")
        for value in ("0", "0.24", "10.01", "nan", "inf", "x"):
            with self.assertRaises(argparse.ArgumentTypeError):
                livesrv.parse_gop_seconds(value)

    def test_encoder_contract(self):
        for encoder in ("mpeg2video", "mpeg2_qsv"):
            for picture in livesrv.PICTURES:
                a = SimpleNamespace(fps=25, rate="12M", picture=picture, grab="ddagrab", encoder=encoder)
                gpu, vf, enc = livesrv.video_options(a, (640, 512), True)
                self.assertFalse(gpu)
                self.assertIn("scale=640:384", vf)
                self.assertIn("pad=640:512:0:64", vf)
                self.assertIn("out_color_matrix=bt709:out_range=tv", vf)
                self.assertEqual(enc[enc.index("-bf") + 1], "0")
                self.assertEqual(enc[enc.index("-g") + 1], "250")
                self.assertEqual(enc[enc.index("-maxrate") + 1], "5500000")
                self.assertLessEqual(int(enc[enc.index("-b:v") + 1]), 5500000)
                self.assertEqual(enc[enc.index("-bufsize") + 1], "1100000")


@unittest.skipUnless(shutil.which("ffmpeg") and PACK.is_file(), "requires ffmpeg and psvpack")
class Pictures(unittest.TestCase):
    def encode(self, picture, size=(640, 448), letterbox=False, qsv=False, frames=30, moving=False):
        w, h = size
        a = SimpleNamespace(fps=30, rate="12M", grab="ddagrab", picture=picture,
                            encoder="mpeg2_qsv" if qsv else "mpeg2video")
        gpu, vf, enc = livesrv.video_options(a, size, letterbox)
        pattern = PATTERN
        if moving:
            # Scroll the entire grid, keeping the RGB patches fixed for level checks.
            pattern = pattern.replace("format=bgra", "scroll=horizontal=0.003:vertical=0.005,format=bgra")
        if gpu:
            src = ["-init_hw_device", "d3d11va=dx", "-init_hw_device", "qsv=qs@dx",
                   "-filter_hw_device", "dx", "-filter_complex", pattern + ",hwupload," + vf]
        else:
            src = ["-f", "lavfi", "-i", pattern, "-vf", vf]
        m2v, log = run(["ffmpeg", "-v", "error", *src, *enc, "-frames:v", str(frames),
                        "-flush_packets", "1", "-f", "mpeg2video", "-"])
        self.assertFalse(log.strip(), log)
        # A finite clip needs an end code for psvpack's 23-bit lookahead in very short final
        # slices. In the live stream the next picture supplies these bits.
        packed, _ = run([str(PACK), "-", "-", "30", "1"], m2v + b"\0\0\1\xb7")
        self.assertEqual(packed[:64].rstrip(b"\0"), f"psv 999999999 30 1 {w} {h}\n".encode())
        at, sizes, types = 64, [], []
        while at < len(packed):
            tag, length = struct.unpack_from("<4sI", packed, at)
            self.assertEqual(tag, b"V\0\0\0")
            ipu, side, records, kind, flags, bdec = struct.unpack_from("<IIHBBI", packed, at + 8)
            self.assertEqual(length, 16 + ipu + side)
            self.assertEqual((ipu % 16, side % 16), (0, 0))
            self.assertTrue(bdec <= records <= w * h // 256)
            types.append(kind)
            sizes.append(length + 16)
            at += length + 16
            self.assertEqual(packed[at - 8:at], b"P" + bytes(7))
        self.assertEqual(len(types), frames)
        self.assertEqual(types[0], 1)
        self.assertEqual(set(types), {1, 2})

        ch = h * 3 // 4 if letterbox else h
        ref = (pattern + f",trim=end_frame={frames},scale={w}:{ch}:flags=spline+accurate_rnd+full_chroma_inp:"
               "in_range=pc:out_color_matrix=bt709:out_range=tv,format=yuv420p")
        if letterbox:
            ref += f",pad={w}:{h}:0:{h // 8}:black"
        # Both filters pass their first input through. Take one decoded frame for level checks.
        graph = ("[0:v]setpts=PTS-STARTPTS[dec];[1:v]split[r1][r2];"
                 "[dec][r1]psnr=shortest=1[p];[p][r2]ssim=shortest=1,select=not(n)")
        raw, log = run(["ffmpeg", "-nostats", "-f", "mpegvideo", "-i", "-", "-f", "lavfi", "-i", ref,
                        "-filter_complex", graph, "-fps_mode", "passthrough", "-pix_fmt", "yuv420p",
                        "-f", "rawvideo", "-"], m2v)
        self.assertEqual(len(raw), w * h * 3 // 2)
        y = (h - ch) // 2 + 16
        for i, expected in enumerate(((16, 128, 128), (235, 128, 128), (63, 102, 240),
                                      (173, 42, 26), (32, 240, 118))):
            x = (2 * i + 1) * w // 10
            u = w * h + y // 2 * (w // 2) + x // 2
            sample = raw[y * w + x], raw[u], raw[u + w * h // 4]
            for actual, level in zip(sample, expected):
                self.assertAlmostEqual(actual, level, delta=4, msg=(picture, sample, expected))
        if letterbox:
            for row in (8, h - 8):
                self.assertAlmostEqual(raw[row * w + w // 2], 16, delta=2)
        psnr = float(re.search(r"PSNR y:([\d.]+)", log)[1])
        ssim = float(re.search(r"SSIM Y:([\d.]+)", log)[1])
        rate = sum(sizes) * 8 * a.fps / frames / 1e6
        print(f"{a.encoder} {picture:8} {w}x{h} {frames}f  Y: {psnr:.2f} dB SSIM {ssim:.4f}  "
              f"PSV {rate:.2f} Mbit/s  max {max(sizes) / 1024:.1f} KiB", flush=True)
        if frames >= a.fps and w == 640:
            peak = max(sum(sizes[i:i + a.fps]) for i in range(frames - a.fps + 1)) * 8 / 1e6
            self.assertLess(peak, 7.0)
        return psnr, ssim

    def test_sd(self):
        scores = {p: self.encode(p) for p in livesrv.PICTURES}
        for p in ("balanced", "detail"):
            self.assertGreater(scores[p][0], scores["classic"][0])
            self.assertGreater(scores[p][1], scores["classic"][1])

    def test_moving_grid(self):
        for qsv in ([False, True] if QSV else [False]):
            self.encode("balanced", (640, 512), qsv=qsv, frames=90, moving=True)

    def test_modes(self):
        self.encode("balanced", (640, 512), letterbox=True, frames=5)
        self.encode("detail", (640, 448), letterbox=True, frames=5)
        self.encode("balanced", (1280, 720), frames=5)

    @unittest.skipUnless(QSV, "set STIM_TEST_QSV=1 on Windows with Intel Quick Sync")
    def test_qsv(self):
        for p in livesrv.PICTURES:
            with self.subTest(picture=p):
                self.encode(p, qsv=True)
        self.encode("balanced", (640, 512), letterbox=True, qsv=True, frames=5)
        self.encode("balanced", (1280, 720), qsv=True, frames=5)


if __name__ == "__main__":
    unittest.main()
