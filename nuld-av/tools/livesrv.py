"""The PC's screen, live, to nuld-av on a PS2 (nav_net_open + nav_play_live), on UDP port 8091.

When the PS2 asks, ffmpeg starts capturing the screen (gdigrab, Windows), scales it to the requested size and encodes MPEG-2
with I and P pictures; tools/psvpack repacks each picture as it leaves the encoder and it goes to the PS2 at once by
netring.irx's fast path (tools/fastsrv.py). When the PS2 leaves, both stop. With --audio, what Windows plays goes
along as MP2 ('A' chunks, for nav_live_audio): `pip install soundcard numpy`.

usage: python tools/livesrv.py [--picture balanced] [--rate 12M] [--fps 30] [--title "a window's title"] [--audio]
       (tools/psvpack.exe if it is there: tools/build_psvpack.bat; else ./tools/psvpack through WSL, run from the
       project folder. ffmpeg in PATH)
"""
import argparse
import collections
import os
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import fastsrv


def audio_feed(live):
    """Windows' sound to the audio ffmpeg, 10 ms at a time, for as long as the stream lives. soundcard pads silence
    with zeros (WASAPI loopback itself sends nothing while nothing plays), so ffmpeg's input never starves."""
    import warnings

    import numpy as np
    import soundcard as sc
    warnings.filterwarnings("ignore", category=sc.SoundcardRuntimeWarning)  # "data discontinuity": every hiccup
    try:
        mic = sc.get_microphone(sc.default_speaker().name, include_loopback=True)
        with mic.recorder(samplerate=48000, channels=2, blocksize=480) as r:
            while not live.closed:
                pcm = (np.clip(r.record(numframes=480), -1, 1) * 32767).astype("<i2").tobytes()
                try:
                    live.affmpeg.stdin.write(pcm)
                except (OSError, ValueError):  # closed
                    break
    except Exception as e:
        print(f"live: audio capture stopped ({type(e).__name__}: {e})", flush=True)


# Pictures made and not yet taken by the PS2 before they are given up: its network or its decoder is not keeping up,
# and everything behind them (the sound too) would come out that much late, later and later. They are dropped, the
# capture starts again (its first picture is a whole one: nothing after it needs the dropped ones). The bit rate
# stays: on the console these were hiccups of the network at a tenth of what it carries, and 3/4 less each time
# left the picture at 3 Mbit/s for nothing. 20 pictures, 2/3 s: at 6 it fired on the clumps a busy PC makes (the
# pictures come late and then together), which the network clears in a tenth of a second at 2.6 MB/s and the PS2
# by showing the newest; starting the capture again costs half a second of stillness, a jolt every two minutes
BEHIND = 20


# Above the game: with one filling the CPU (Fortnite on a 4-core laptop, 2026-11-15) pictures came up to 1.6 s late
# and the sound up to 320 ms, at normal priority. This process too (Live.__init__): it paces the datagrams
HIGH = getattr(subprocess, "HIGH_PRIORITY_CLASS", 0)


PICTURES = ("balanced", "detail", "smooth", "classic", "composite", "adaptive")


def capture_fps(a):
    """Real capture rate for blended output: x2 asks for half, x3 for a third."""
    step = getattr(a, "interp_step", 2)
    return a.fps // step if getattr(a, "interpolate", False) else a.fps


def parse_rate(value):
    """As before, a bare number means Mbit/s. Validate before starting the capture thread."""
    text = str(value).lower()
    try:
        mbps = float(text[:-1] if text.endswith(("k", "m")) else text)
        if text.endswith("k"):
            mbps /= 1000
        if 0.5 <= mbps <= 100:
            return round(mbps * 1_000_000)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a video rate from 0.5M to 100M, e.g. 5M or 4500k")


OSD_FONT = Path(__file__).resolve().parents[2] / "link/tools/fonts/IBMPlexMono-Medium.ttf"


def overlay_label(a):
    """Initial/fallback caption: output rate and how many of those pictures are generated."""
    generated = a.fps - capture_fps(a) if getattr(a, "interpolate", False) else 0
    return f"{a.fps:.1f} FPS  +{generated:.1f} gen"


def overlay_filter(a, width):
    """FFmpeg drawtext options for the optional in-stream FPS caption (ASCII-safe paths)."""
    source = getattr(a, "fps_text", None)
    if not source or not OSD_FONT.is_file():
        raise ValueError("FPS counter needs a caption file and the bundled IBM Plex Mono font")
    def escape(path):
        return str(path).replace("\\", "/").replace(":", "\\:")
    # Keep the text clear of the overscan edge. Letterboxed SD puts it in the top black bar.
    size = 28 if width >= 1280 else 18
    return (f"drawtext=fontfile='{escape(OSD_FONT)}':textfile='{escape(source)}':reload=1:"
            f"fontsize={size}:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=5:"
            "x=w-tw-24:y=24")


def video_rate(a, width):
    # MPEG-2 budget, before PS2V side data (~6%), MP2, UDP overhead, feedback and retries.
    # Leave room for bursts on 10 Mbit/s half duplex in SD. HD assumes the 2600 KiB/s fast path.
    bits = a.rate if isinstance(a.rate, int) else parse_rate(a.rate)
    sd_limit = 6_200_000 if getattr(a, "boost", False) else 5_500_000
    return min(bits, sd_limit if width == 640 else 16_000_000)


def video_options(a, size, letterbox):
    """Return (use D3D11 surfaces, filter chain, encoder arguments) for a BGRA capture."""
    picture = getattr(a, "picture", "balanced")
    overlay = bool(getattr(a, "overlay", False))
    w, h = size
    ch = h * 3 // 4 if letterbox else h
    qsv = getattr(a, "encoder", "mpeg2video") == "mpeg2_qsv"
    # The IPU reads progressive I/P 4:2:0 with the default matrices. Both GS paths in nav.c
    # expand limited-range BT.709, including 480i and 576i. psvpack carries no colour tags.
    bits = video_rate(a, w)
    # A target below maxrate selects QSV VBR. CBR stuffed the test clip with padding
    # that psvpack discards while leaving less detail in the coded macroblocks.
    target = bits * 9 // 10 if qsv and picture != "classic" else bits
    enc = ["-c:v", "mpeg2_qsv" if qsv else "mpeg2video", "-bf", "0", "-g", str(a.fps * 10),
           "-b:v", str(target), "-maxrate", str(bits), "-bufsize", str(bits // 5),
           "-colorspace", "bt709", "-color_range", "tv"]
    if qsv:
        enc += ["-async_depth", "1"]
    else:
        enc += ["-dc", "10", "-flags", "+low_delay"]
        if picture == "detail":
            # mkpsv's more expensive rate-distortion decisions and SATD motion search.
            enc += ["-mbd", "rd", "-trellis", "2", "-cmp", "satd", "-subcmp", "satd"]

    # On the HD 520 the VPP downscale to SD lost fine grid lines even in HQ mode.
    # Keep the zero-copy path for HD, and for smooth / classic on CPU-bound PCs.
    use_vpp = picture in ("smooth", "classic") or (picture == "balanced" and w == 1280)
    interpolate = bool(getattr(a, "interpolate", False))
    interp_step = getattr(a, "interp_step", 2)
    if interpolate and (w != 640 or a.fps not in (50, 60) or interp_step not in (2, 3)
                        or a.fps % interp_step):
        raise ValueError("temporal interpolation requires SD at 50 or 60 Hz, in 2x or 3x")
    if qsv and getattr(a, "grab", "gdigrab") == "ddagrab" and not letterbox and use_vpp and not interpolate and not overlay:
        # No readback. Without explicit RGB input, HD 520 VPP produced 601 even with out_color_matrix;
        # forcing PC range here also compressed the levels twice (black 29, white 218).
        mode = {"balanced": "hq", "smooth": "low_power", "classic": "auto"}[picture]
        vf = ("hwmap=derive_device=qsv,setparams=colorspace=gbr:range=unspecified,"
              f"vpp_qsv=w={w}:h={h}:format=nv12:out_color_matrix=bt709:out_range=tv:"
              f"scale_mode={mode}:async_depth=1")
        return True, vf, enc

    # D3D11 VPP can silently skip detail enhancement. For detail and letterbox, filter on
    # the CPU even with Quick Sync, then pass NV12 to the hardware encoder.
    kernel, amount = {"balanced": ("bicubic", 0.12), "detail": ("lanczos", 0.18),
                      "smooth": ("bicubic", -0.20), "classic": ("bilinear", 0),
                      "composite": ("bicubic", 0), "adaptive": ("spline", 0)}[picture]
    flags = kernel if picture == "classic" else kernel + "+accurate_rnd+full_chroma_inp"
    vf = (f"scale={w}:{ch}:flags={flags}:in_range=pc:out_color_matrix=bt709:out_range=tv,"
          "format=yuv420p")
    if amount:
        # Luma only, before adding black bars. Keep edge overshoot within video levels.
        vf += f",unsharp=3:3:{amount}:3:3:0,limiter=16:235:1"
    if picture == "composite":
        # Preserve horizontal luma edges, soften alternating TV lines and reduce horizontal
        # colour ringing. Unity DC gain (sum 16 on Y, 8 on Cb/Cr). Do this before padding.
        vf += (",convolution=0m='0 1 0 -1 16 -1 0 1 0':0rdiv=0.0625:"
               "1m='0 0 0 1 6 1 0 0 0':1rdiv=0.125:2m='0 0 0 1 6 1 0 0 0':2rdiv=0.125,"
               "limiter=16:235:1")
    elif picture == "adaptive":
        # CAS only on luma: sharpening Cb/Cr accentuates colour bleed on composite.
        vf += ",cas=strength=0.28:planes=1,limiter=16:235:1"
    if interpolate:
        # Progressive PC frames, before PS2 interlacing: x2 creates the midpoint,
        # x3 also the third points (20 -> 60). Lower scene values exclude more
        # abrupt luma changes from blending at the expense of some judder there.
        scene = getattr(a, "scene", 7)
        if not 0 < scene <= 100:
            raise ValueError("scene threshold must be above 0 and at most 100")
        vf += f",framerate=fps={a.fps}:scene={scene:g}:flags=scd"
    if overlay:
        # After frame generation (so the caption itself is not blended or ghosted), before padding.
        vf += "," + overlay_filter(a, w)
    if letterbox:
        vf += f",pad={w}:{h}:0:{h // 8}:black"
    if qsv:
        vf += ",format=nv12"
    return False, vf, enc


class Live:
    """ffmpeg -> psvpack -> whole pictures (and MP2 frames), handed to fastsrv as they come.
    a: fps, rate (bits/s or "12M"), picture (default "balanced"), title, grab ("gdigrab" / "ddagrab"),
    encoder ("mpeg2video" / "mpeg2_qsv"), region ("X,Y,WxH"), audio (bool), audio_rate ("192k")."""

    def __init__(self, a):
        self.a, self.audio = a, getattr(a, "audio", False)
        # Stream size chosen by the PS2 (Stim Link): 1280x720 for 720p, 640x448 / 640x512 for SD 480i / 576i.
        # letterbox puts 16:9 content in 3/4 of the frame height with black bars (SD on a 4:3 TV).
        sz = getattr(a, "size", None) or (1280, 720)
        self.size = (int(sz[0]), int(sz[1]))
        self.letterbox = bool(getattr(a, "letterbox", False)) and self.size[0] < 1280
        capture = f", captured at {capture_fps(a)} fps" if getattr(a, "interpolate", False) else ""
        print(f"live: {getattr(a, 'picture', 'balanced')}, {a.fps} fps{capture}, "
              f"video budget {video_rate(a, self.size[0]) / 1e6:g} Mbit/s", flush=True)
        if HIGH:
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), HIGH)  # -1: this process
        if self.audio:
            # An ffmpeg of its own for the sound, MP2, a frame per datagram to this local port (audio_reader). Not the
            # video's: ffmpeg keeps its inputs in step, so each hiccup of the capture under a game held the sound
            # back too, and each restart of the capture cut it.
            # 48000 Hz declared as 4000 and set right by asetrate: ffmpeg cuts raw audio into packets of about a tenth
            # of a second, and the MP2 frames left four at a time every 90 ms (measured; 20-30 ms apart like this).
            # The PS2 holds ~100 ms of sound: it ran dry and then had too much, twice a second
            self.asock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.asock.bind(("127.0.0.1", 0))
            arate = getattr(a, "audio_rate", "192k")
            frame = int(arate.rstrip("kK")) * 1000 * 1152 // 48000 // 8
            self.affmpeg = subprocess.Popen(
                ["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", "4000", "-ac", "2", "-i", "pipe:0",
                 "-af", "asetrate=48000", "-c:a", "mp2", "-b:a", arate, "-flush_packets", "1", "-f", "mp2",
                 f"udp://127.0.0.1:{self.asock.getsockname()[1]}?pkt_size={frame}"],
                stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, creationflags=HIGH)
        self.units, self.cur, self.at, self.ended, self.closed = collections.deque(), b"", 0, False, False
        self.lock = threading.Lock()
        self.made = self.most = self.starts = self.vwait = self.flushed = 0
        self.t0 = self.last = time.time()
        self.ffmpeg = self.pack = None
        self.vgap, self.agap, self.alast = [], [], 0  # s between pictures / sound frames since the last line (watch)
        self.fps_text = None
        self.fps_thread = None
        if getattr(a, "overlay", False):
            if OSD_FONT.is_file():
                self.fps_text = str(Path(tempfile.gettempdir()) / f"stim-fps-{os.getpid()}-{id(self):x}.txt")
                Path(self.fps_text).write_text(overlay_label(a), encoding="ascii")
                a.fps_text = self.fps_text
                self.fps_thread = threading.Thread(target=self.fps_status, daemon=True)
                self.fps_thread.start()
            else:
                a.overlay = False
                print("live: FPS counter off (missing link/tools/fonts/IBMPlexMono-Medium.ttf)", flush=True)
        threading.Thread(target=self.reader, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()
        if self.audio:
            threading.Thread(target=self.audio_reader, daemon=True).start()
            threading.Thread(target=audio_feed, args=(self,), daemon=True).start()

    def fps_status(self):
        """Rewrite the caption twice a second from pictures actually produced by the pipeline.
        Generated FPS is the interpolated share: 1/2 for x2, 2/3 for x3, none without generation.
        The trailing blank alternates so drawtext reloads even on filesystems with one-second mtime.
        """
        step = getattr(self.a, "interp_step", 2)
        generated_share = (1.0 - 1.0 / step) if getattr(self.a, "interpolate", False) else 0.0
        rate = float(self.a.fps)
        last_t, last_made, pad, started = time.monotonic(), self.made, False, False
        while not self.closed:
            time.sleep(0.5)
            if self.closed:
                break
            now, made = time.monotonic(), self.made
            dt, dm = now - last_t, made - last_made
            last_t, last_made = now, made
            if not started:
                if not dm:
                    continue
                started = True
            if dt > 0:
                # Short exponential average keeps the number readable at 50/60 Hz.
                rate += 0.35 * (dm / dt - rate)
            text = f"{rate:.1f} FPS  +{rate * generated_share:.1f} gen" + (" " if pad else "")
            pad = not pad
            tmp = self.fps_text + ".tmp"
            try:
                Path(tmp).write_text(text, encoding="ascii")
                os.replace(tmp, self.fps_text)
            except OSError:
                pass

    def spawn(self):
        a = self.a
        fps = capture_fps(a)
        gpu, vf, enc = video_options(a, self.size, self.letterbox)
        if gpu:
            src = ["-init_hw_device", "d3d11va=dx", "-init_hw_device", "qsv=qs@dx", "-filter_hw_device", "dx",
                   "-filter_complex", f"ddagrab=framerate={fps}:draw_mouse=1,{vf}"]
        elif getattr(a, "grab", "gdigrab") == "ddagrab":
            src = ["-f", "lavfi", "-i", f"ddagrab=framerate={fps}:draw_mouse=1",
                   "-map", "0:v", "-vf", "hwdownload,format=bgra," + vf]
        else:
            src = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1"]
            if getattr(a, "region", None):
                x, y, size = a.region.split(",")
                src += ["-offset_x", x, "-offset_y", y, "-video_size", size]
            src += ["-i", f"title={a.title}" if getattr(a, "title", None) else "desktop",
                    "-map", "0:v", "-vf", vf]
        self.ffmpeg = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-fflags", "nobuffer", "-filter_threads", "2", *src,
             *enc, "-flush_packets", "1", "-f", "mpeg2video", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, creationflags=HIGH)
        # the Windows build if it is there (tools/build_psvpack.bat): through WSL's pipes a picture took ~30 ms more
        exe = Path(__file__).with_name("psvpack.exe")
        pack = [str(exe)] if exe.exists() else ["wsl", "./tools/psvpack"]
        self.pack = subprocess.Popen([*pack, "-", "-", str(a.fps), "1"], stdin=self.ffmpeg.stdout,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, creationflags=HIGH)
        self.last = time.time()
        self.starts += 1

    def kill(self):
        for p in (self.ffmpeg, self.pack):
            if p:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)

    def exactly(self, n):
        b = b""
        while len(b) < n:
            d = self.pack.stdout.read(n - len(b))
            if not d:
                raise EOFError
            b += d
        return b

    def reader(self):
        """psvpack's output cut into pictures: header (the stream's first time) + 'V' chunk + 'P' chunk. When the
        capture ends or stops giving pictures (watch), it is started again and the stream goes on with its first
        picture, a whole one: the screen can't be captured while Windows shows a UAC prompt or a game takes it for
        itself (gdigrab: "Failed to capture image (error 5)"), and ffmpeg kept running on its audio input with the
        video dead, so the PS2 stayed on the last picture (console, 2026-11-15, Fortnite starting)."""
        while not self.closed:
            self.spawn()
            late = False
            try:
                unit = self.exactly(64)  # each psvpack's own header: the PS2 gets the first one only
                if self.made:
                    unit = b""
                while True:
                    head = self.exactly(8)
                    unit += head + self.exactly(struct.unpack_from("<I", head, 4)[0])
                    if head[:1] == b"P":
                        with self.lock:
                            self.units.append((1, unit))
                            self.made += 1
                            self.vwait += 1
                            self.most = max(self.most, self.vwait)
                            late = self.vwait > BEHIND and not self.closed
                            if late:  # see BEHIND
                                self.units.clear()
                                self.vwait, self.flushed = 0, self.flushed + 1
                        self.vgap.append(time.time() - self.last)
                        self.last = time.time()
                        unit = b""
                        if late:
                            print(f"live: the PS2 was {BEHIND} pictures behind: they are dropped", flush=True)
                            raise EOFError
            except (EOFError, OSError, ValueError):
                pass
            self.kill()
            if not self.closed and not late:
                print(f"live: the capture stopped after {self.made} pictures; starting it again", flush=True)
                time.sleep(0.5)
        self.ended = True

    def watch(self):  # a capture alive and silent for 2 s is as dead as one that left
        n = 0
        while not self.closed:
            time.sleep(0.5)
            if time.time() - self.last > 2:
                self.last = time.time()
                self.kill()
            n += 1
            if n % 10 == 0 and self.vgap:  # every 5 s: how evenly the PC makes them (a game takes its share of it)
                v, a, self.vgap, self.agap = sorted(self.vgap), sorted(self.agap), [], []
                print(f"live: {len(v)} pictures in 5 s, {sum(g > 0.05 for g in v)} of them over 50 ms after the one "
                      f"before (longest {v[-1] * 1000:.0f} ms); sound frames at most {a[-1] * 1000 if a else 0:.0f} ms apart",
                      flush=True)

    def audio_reader(self):  # an MP2 frame -> an 'A' chunk and padding to 16 bytes, once the stream has begun
        try:
            while not self.closed:
                d = self.asock.recv(4096)
                now = time.time()
                self.agap.append(now - (self.alast or now))
                self.alast = now
                if self.made:
                    pad = -len(d) % 16
                    with self.lock:
                        self.units.append((0, struct.pack("<B3xI", ord("A"), len(d)) + d +
                                           struct.pack("<B3xI", ord("P"), pad) + bytes(pad)))
        except OSError:
            pass

    def read(self, n):
        with self.lock:
            d = b""
            while len(d) < n:
                if self.at >= len(self.cur):
                    if not self.units:
                        break
                    video, self.cur = self.units.popleft()
                    self.at, self.vwait = 0, self.vwait - video
                k = self.cur[self.at:self.at + n - len(d)]
                self.at += len(k)
                d += k
            # short only when nothing more is waiting: the PS2 hands what it has to its player at once on a short
            # datagram, and one such for each of a row of small pictures is more than it can do
            if not d:
                return b"" if self.ended else None
            return d

    def close(self):
        dt = time.time() - self.t0
        print(f"live: {self.made} pictures in {dt:.0f} s ({self.made / max(dt, 1e-3):.1f}/s), at most {self.most} waiting "
              f"for the PS2 to take them, the capture started {self.starts} times, {self.flushed} of them to catch up",
              flush=True)
        self.closed = self.ended = True
        self.kill()
        if self.audio:
            self.affmpeg.kill()
            self.asock.close()
        if self.fps_thread:
            self.fps_thread.join(timeout=1.5)
        if self.fps_text:
            Path(self.fps_text).unlink(missing_ok=True)


def add_args(ap):
    ap.add_argument("--picture", choices=PICTURES, default="balanced",
                    help="balanced, detail, smooth, classic, composite (RCA) or adaptive (luma CAS)")
    ap.add_argument("--rate", type=parse_rate, default="12M",
                    help="video budget (default 12M; capped at 5.5M SD / 16M HD)")
    ap.add_argument("--fps", type=int, default=30, choices=(24, 25, 30))
    ap.add_argument("--title", help="one window instead of the desktop")
    ap.add_argument("--region", help="X,Y,WxH of the desktop (physical pixels) instead of all of it")
    ap.add_argument("--grab", default="gdigrab", choices=["gdigrab", "ddagrab"], help="how the screen is captured")
    ap.add_argument("--encoder", default="mpeg2video", choices=["mpeg2video", "mpeg2_qsv"],
                    help="mpeg2_qsv: Intel Quick Sync, when a game needs the CPU")
    ap.add_argument("--audio", action="store_true", help="what Windows plays, as MP2 (pip install soundcard numpy)")
    ap.add_argument("--audio-rate", default="192k")
    ap.add_argument("--fps-counter", action="store_true", help="burn total and generated FPS into the picture")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_args(ap)
    a = ap.parse_args()
    if not Path(__file__).with_name("psvpack.exe").exists():
        subprocess.run(["wsl", "true"], capture_output=True)  # WSL up before the first picture needs it (seconds, cold)
    fastsrv.serve(8091, lambda what: Live(a), "live")
    print("waiting for the PS2 on UDP 8091", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
