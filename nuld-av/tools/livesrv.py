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
import math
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


def parse_gop_seconds(value):
    try:
        seconds = float(value)
        if 0.25 <= seconds <= 10:
            return seconds
    except (TypeError, ValueError):
        pass
    raise argparse.ArgumentTypeError("GOP must be between 0.25 and 10 seconds")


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
    enc = ["-c:v", "mpeg2_qsv" if qsv else "mpeg2video", "-bf", "0", "-g", str(int(a.fps * getattr(a, "gop_seconds", 10.0) + 0.5)),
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


def capture_command(a, size, letterbox=False):
    """FFmpeg argv shared by the real stream and explicit one-frame diagnostic."""
    fps = capture_fps(a)
    gpu, vf, enc = video_options(a, size, letterbox)
    if gpu:
        src = ["-init_hw_device", "d3d11va=dx", "-init_hw_device", "qsv=qs@dx", "-filter_hw_device", "dx",
               "-filter_complex", f"ddagrab=framerate={fps}:draw_mouse=1,{vf}"]
    elif getattr(a, "grab", "gdigrab") == "ddagrab":
        src = ["-f", "lavfi", "-i", f"ddagrab=framerate={fps}:draw_mouse=1",
               "-map", "0:v", "-vf", "hwdownload,format=bgra," + vf]
    else:
        src = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1"]
        if getattr(a, "region", None):
            x, y, region_size = a.region.split(",")
            src += ["-offset_x", x, "-offset_y", y, "-video_size", region_size]
        src += ["-i", f"title={a.title}" if getattr(a, "title", None) else "desktop",
                "-map", "0:v", "-vf", vf]
    return ["ffmpeg", "-loglevel", "error", "-fflags", "nobuffer", "-filter_threads", "2", *src,
            *enc, "-flush_packets", "1", "-f", "mpeg2video", "-"]


def check_capture(a, size, timeout=12):
    """Check capture + MPEG-2 encoding only. No packer, files, audio or network."""
    cmd = capture_command(a, size)
    cmd = [cmd[0], "-nostdin", *cmd[1:-3], "-frames:v", "1", *cmd[-3:]]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise RuntimeError("FFmpeg is not on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"FFmpeg did not produce a frame within {timeout} s.") from exc
    except OSError as exc:
        raise RuntimeError(f"could not start FFmpeg: {exc}") from exc
    if result.returncode:
        reason = result.stderr.decode(errors="replace").strip()[-1400:]
        raise RuntimeError(reason or f"FFmpeg exited with code {result.returncode}.")
    # Sequence and picture headers; successful process exit alone can mean zero frames.
    if b"\x00\x00\x01\xb3" not in result.stdout or b"\x00\x00\x01\x00" not in result.stdout:
        raise RuntimeError("FFmpeg exited without a complete MPEG-2 picture header.")


def percentile_ms(samples, percentile):
    """Nearest-rank percentile for monotonic time intervals in seconds."""
    if not samples:
        return None
    ordered = sorted(samples)
    rank = max(1, math.ceil(len(ordered) * percentile / 100))
    return 1000 * ordered[rank - 1]


class RecoveryStats:
    """Host time from queue overrun to the next valid I picture enqueued."""
    def __init__(self):
        self.since = None
        self.samples = collections.deque(maxlen=512)

    def start(self, now):
        if self.since is None:
            self.since = now

    def ready(self, now):
        if self.since is not None:
            self.samples.append(max(0, now - self.since))
            self.since = None

    def snapshot(self, final):
        samples = tuple(self.samples)
        self.samples.clear()
        return samples, bool(final and self.since is not None)



class Live:
    """ffmpeg -> psvpack -> whole pictures (and MP2 frames), handed to fastsrv as they come.
    a: fps, rate (bits/s or "12M"), picture (default "balanced"), title, grab ("gdigrab" / "ddagrab"),
    encoder ("mpeg2video" / "mpeg2_qsv"), region ("X,Y,WxH"), audio (bool), audio_rate ("192k")."""

    def __init__(self, a):
        self.a, self.audio = a, getattr(a, "audio", False)
        self.video_queue_frames = getattr(a, "video_queue_frames", BEHIND)
        # Stream size chosen by the PS2 (Stim Link): 1280x720 for 720p, 640x448 / 640x512 for SD 480i / 576i.
        # letterbox puts 16:9 content in 3/4 of the frame height with black bars (SD on a 4:3 TV).
        sz = getattr(a, "size", None) or (1280, 720)
        self.size = (int(sz[0]), int(sz[1]))
        self.letterbox = bool(getattr(a, "letterbox", False)) and self.size[0] < 1280
        capture = f", captured at {capture_fps(a)} fps" if getattr(a, "interpolate", False) else ""
        print(f"live: {getattr(a, 'picture', 'balanced')}, {a.fps} fps{capture}, "
              f"video budget {video_rate(a, self.size[0]) / 1e6:g} Mbit/s; "
              f"restart above {self.video_queue_frames} queued pictures", flush=True)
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
        self.header_started = False
        self.stream_header = b""
        self.dropped_video = self.dropped_audio = 0
        self.audio_max = getattr(a, "audio_queue_frames", 0)
        self.audio_wait = self.audio_trimmed = 0
        self.made = self.most = self.starts = self.vwait = self.flushed = 0
        self.t0 = self.last = time.monotonic()
        self.ffmpeg = self.pack = None
        # Fixed-size diagnostic windows. FIFO policy and packet bytes are unchanged.
        self.vgap, self.agap = collections.deque(maxlen=512), collections.deque(maxlen=512)
        self.alast = None
        self.queue_age = collections.deque(maxlen=512) if getattr(a, "queue_stats", False) else None
        self.recovery = RecoveryStats() if self.queue_age is not None else None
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
        self.ffmpeg = subprocess.Popen(
            capture_command(a, self.size, self.letterbox),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, creationflags=HIGH)
        # the Windows build if it is there (tools/build_psvpack.bat): through WSL's pipes a picture took ~30 ms more
        exe = Path(__file__).with_name("psvpack.exe")
        pack = [str(exe)] if exe.exists() else ["wsl", "./tools/psvpack"]
        self.pack = subprocess.Popen([*pack, "-", "-", str(a.fps), "1"], stdin=self.ffmpeg.stdout,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, creationflags=HIGH)
        self.last = time.monotonic()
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
                header = self.exactly(64)  # every capture produces its own header
                with self.lock:
                    if self.header_started and header != self.stream_header:
                        raise ValueError("capture metadata changed midstream")
                unit, needs_i = b"", True
                while True:
                    head = self.exactly(8)
                    unit += head + self.exactly(struct.unpack_from("<I", head, 4)[0])
                    if head[:1] == b"P":
                        fresh_i = needs_i
                        if needs_i:
                            # A V chunk starts with an 8-byte chunk header, then
                            # the PS2V picture header with picture type at byte 10.
                            if len(unit) < 32 or unit[0:1] != b"V" or unit[18] != 1:
                                unit = b""
                                continue
                            needs_i = False
                        late = self.enqueue_picture(header, unit, time.monotonic(), fresh_i=fresh_i)
                        unit = b""
                        if late:
                            print(f"live: more than {self.video_queue_frames} pictures queued; restarting capture at a new I picture",
                                  flush=True)
                            raise EOFError
            except (EOFError, OSError, ValueError):
                pass
            self.kill()
            if not self.closed and not late:
                print(f"live: the capture stopped after {self.made} pictures; starting it again", flush=True)
                time.sleep(0.5)
        self.ended = True

    def enqueue_picture(self, header, unit, now, *, fresh_i=False):
        with self.lock:
            # A capture restart can discard every queued picture before any bytes
            # reach fastsrv. Keep the header outside the discardable FIFO until read.
            if not self.header_started:
                self.stream_header = header
            self.units.append((1, unit, now if self.queue_age is not None else None))
            self.vgap.append(max(0, now - self.last))
            self.last = now
            self.made += 1
            self.vwait += 1
            self.most = max(self.most, self.vwait)
            if self.vwait <= self.video_queue_frames or self.closed:
                if fresh_i and self.recovery is not None and not self.closed:
                    self.recovery.ready(now)
                return False
            if self.recovery is not None:
                self.recovery.start(now)
            # Only unstarted units may be removed. Preserve self.cur and let the
            # reader start a fresh encoder instead of keeping orphaned P pictures.
            self.dropped_video += self.vwait
            if self.audio_max and self.header_started:
                # Only opted-in recent audio is retained across a video restart.
                # Leave any started unit alone; FIFO and chunk pairs stay intact.
                self.units = collections.deque(unit for unit in self.units if not unit[0])
            else:
                self.dropped_audio += self.audio_wait
                self.units.clear()
                self.audio_wait = 0
            self.vwait, self.flushed = 0, self.flushed + 1
            return True

    def watch(self):  # a capture alive and silent for 2 s is as dead as one that left
        n = 0
        while not self.closed:
            time.sleep(0.5)
            now = time.monotonic()
            with self.lock:
                expired = now - self.last > 2
                if expired:
                    self.last = now
            if expired:
                self.kill()
            n += 1
            if n % 10 == 0:
                self.report_cadence()
                self.report_recovery()

    def report_cadence(self):
        with self.lock:
            v, a = tuple(self.vgap), tuple(self.agap)
            self.vgap.clear()
            self.agap.clear()
            ages = tuple(self.queue_age) if self.queue_age is not None else ()
            if self.queue_age is not None:
                self.queue_age.clear()
            waiting, resets = self.vwait, self.flushed
        if v:  # every 5 s: how evenly the PC makes them (a game takes its share of it)
            print(f"live: {len(v)} pictures in 5 s, {sum(g > 0.05 for g in v)} of them over 50 ms after the one "
                  f"before (longest {max(v) * 1000:.0f} ms); sound frames at most {max(a, default=0) * 1000:.0f} ms apart",
                  flush=True)
        if ages:
            print(f"live queue (host only): n={len(ages)} "
                  f"p50={percentile_ms(ages, 50):.1f}ms p95={percentile_ms(ages, 95):.1f}ms "
                  f"p99={percentile_ms(ages, 99):.1f}ms waiting={waiting} restarts={resets}",
                  flush=True)

    def report_recovery(self, final=False):
        if self.recovery is None:
            return
        with self.lock:
            if self.closed and not final:
                return
            samples, incomplete = self.recovery.snapshot(final)
        if samples or incomplete:
            p50, p95 = (f"{percentile_ms(samples, pct):.1f}ms" if samples else "n/a" for pct in (50, 95))
            print(f"live recovery (host only): n={len(samples)} p50={p50} p95={p95} "
                  f"incomplete={int(incomplete)}", flush=True)

    def enqueue_audio(self, data, now):
        with self.lock:
            self.agap.append(0 if self.alast is None else now - self.alast)
            self.alast = now
            # Do not let audio overtake the stream header after a startup flush.
            if self.header_started or self.vwait:
                pad = -len(data) % 16
                if self.audio_max and self.audio_wait >= self.audio_max:
                    for i, unit in enumerate(self.units):
                        if not unit[0]:
                            del self.units[i]
                            self.audio_wait -= 1
                            self.audio_trimmed += 1
                            break
                self.units.append((0, struct.pack("<B3xI", ord("A"), len(data)) + data +
                                   struct.pack("<B3xI", ord("P"), pad) + bytes(pad), now if self.audio_max else None))
                self.audio_wait += 1

    def audio_reader(self):  # an MP2 frame -> an 'A' chunk and padding to 16 bytes, once the stream has begun
        try:
            while not self.closed:
                d = self.asock.recv(4096)
                self.enqueue_audio(d, time.monotonic())
        except OSError:
            pass

    def read(self, n):
        with self.lock:
            d = b""
            while len(d) < n:
                if self.at >= len(self.cur):
                    if not self.units:
                        break
                    video, unit, enqueued = self.units.popleft()
                    if not video:
                        self.audio_wait -= 1
                        if enqueued is not None and time.monotonic() - enqueued > self.audio_max * .024:
                            self.audio_trimmed += 1
                            continue
                    self.cur = unit
                    if video and not self.header_started:
                        self.cur = self.stream_header + self.cur
                        self.header_started = True
                    if video and self.queue_age is not None and enqueued is not None:
                        self.queue_age.append(max(0, time.monotonic() - enqueued))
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
        dt = time.monotonic() - self.t0
        print(f"live: {self.made} pictures in {dt:.0f} s ({self.made / max(dt, 1e-3):.1f}/s), at most {self.most} waiting "
              f"for the PS2 to take them, the capture started {self.starts} times, {self.flushed} to catch up; "
              f"catch-up discarded {self.dropped_video} queued video and {self.dropped_audio} queued audio units; "
              f"audio queue trimmed {self.audio_trimmed} units",
              flush=True)
        self.closed = self.ended = True
        self.report_recovery(final=True)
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
    ap.add_argument("--gop-seconds", type=parse_gop_seconds, default=10.0,
                    help="experimental I-frame interval in seconds, 0.25–10 (default: 10)")
    ap.add_argument("--title", help="one window instead of the desktop")
    ap.add_argument("--region", help="X,Y,WxH of the desktop (physical pixels) instead of all of it")
    ap.add_argument("--grab", default="gdigrab", choices=["gdigrab", "ddagrab"], help="how the screen is captured")
    ap.add_argument("--encoder", default="mpeg2video", choices=["mpeg2video", "mpeg2_qsv"],
                    help="mpeg2_qsv: Intel Quick Sync, when a game needs the CPU")
    ap.add_argument("--audio", action="store_true", help="what Windows plays, as MP2 (pip install soundcard numpy)")
    ap.add_argument("--audio-rate", default="192k")
    ap.add_argument("--audio-queue-frames", type=int, choices=range(0, 11), default=0,
                    help="experimental host queue: keep up to N fresh MP2 frames (24 ms each; 0 keeps legacy)")
    ap.add_argument("--video-queue-frames", type=int, choices=range(4, BEHIND + 1), metavar="4..20", default=BEHIND,
                    help="experimental: restart capture when queued video exceeds N whole pictures (default: 20)")
    ap.add_argument("--queue-stats", action="store_true",
                    help="log host pack-to-transport queue wait p50/p95/p99 (not console or display latency)")
    ap.add_argument("--transport-stats", action="store_true",
                    help="report UDP video resends and sender-to-cumulative-ACK age")
    ap.add_argument("--fps-counter", action="store_true", help="burn total and generated FPS into the picture")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_args(ap)
    a = ap.parse_args()
    if not Path(__file__).with_name("psvpack.exe").exists():
        subprocess.run(["wsl", "true"], capture_output=True)  # WSL up before the first picture needs it (seconds, cold)
    fastsrv.serve(8091, lambda what: Live(a), "live", transport_stats=a.transport_stats)
    print("waiting for the PS2 on UDP 8091", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
