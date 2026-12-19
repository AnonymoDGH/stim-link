"""Offline MPEG-2/PS2V GOP comparison (no transport, capture or PS2 required)."""
import argparse
import json
from math import ceil, isfinite
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from types import SimpleNamespace

import livesrv

W, H, FPS = 640, 448, 30
END = b"\0\0\1\xb7"
SCENES = {
    "grid": "testsrc=size=960x540:rate=30,drawgrid=w=31:h=27:t=1:c=white@0.8",
    "motion": "testsrc2=size=960x540:rate=30,noise=alls=12:allf=t:all_seed=37",
    "cuts": ("testsrc2=size=960x540:rate=30,negate=enable='between(mod(n,90),45,89)'"),
}
CHUNK = struct.Struct("<4sI")
PIC = struct.Struct("<IIHBBI")


def call(command, data=None, cwd=None):
    return subprocess.run(command, input=data, cwd=cwd, capture_output=True,
                          check=True, timeout=180).stdout


def parse_psv(data, count):
    expected = f"psv 999999999 {FPS} 1 {W} {H}\n".encode().ljust(64, b"\0")
    if data[:64] != expected:
        raise ValueError("unexpected PS2V stream header")
    rows, at = [], 64
    while at < len(data):
        if len(data) - at < 32:
            raise ValueError("truncated picture")
        tag, size = CHUNK.unpack_from(data, at)
        ipu, side, records, kind, _, bdec = PIC.unpack_from(data, at + 8)
        pad = at + 8 + size
        if (tag != b"V\0\0\0" or size != 16 + ipu + side or ipu % 16 or side % 16
                or kind not in (1, 2) or not bdec <= records <= W * H // 256
                or data[pad:pad + 8] != b"P" + bytes(7)):
            raise ValueError(f"invalid PS2V picture at byte {at}")
        rows.append((kind, size + 16))
        at = pad + 8
    if len(rows) != count or not rows or rows[0][0] != 1:
        raise ValueError("unexpected PS2V picture count or missing initial I")
    return rows


def describe(values):
    if not values:
        return None
    s = sorted(values)
    return {"n": len(s), "p50": s[ceil(.50 * len(s)) - 1], "p95": s[ceil(.95 * len(s)) - 1],
            "p99": s[ceil(.99 * len(s)) - 1], "max": s[-1]}


def transport_budget(rows):
    sizes = [size for _, size in rows]
    peaks = {}
    for n in (3, 8):  # exact 100 ms and 266.7 ms at 30 fps
        n = min(n, len(sizes))
        peaks[f"peak_{n}_frames_mbps"] = max(sum(sizes[i:i+n]) for i in range(len(sizes) - n + 1)) * 8 * FPS / n / 1e6
    keys = [i for i, (kind, _) in enumerate(rows) if kind == 1]
    return {"psv_mbps": (64 + sum(sizes)) * 8 * FPS / len(sizes) / 1e6, "all_bytes": describe(sizes),
            "i_bytes": describe([sizes[i] for i in keys]),
            "p_bytes": describe([size for kind, size in rows if kind == 2]),
            "i_positions": keys, **peaks}


def benchmark(args, root):
    base = SimpleNamespace(fps=FPS, rate=args.rate, picture="balanced", encoder="mpeg2video")
    _, vf, _ = livesrv.video_options(base, (W, H), False)
    ff = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-filter_threads", "1", "-filter_complex_threads", "1"]
    raw_in = ["-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size", f"{W}x{H}", "-framerate", str(FPS)]
    result = []
    for name in args.scenes:
        call(ff + ["-f", "lavfi", "-i", SCENES[name] + ",format=bgra", "-vf", vf,
                   "-frames:v", str(args.frames), "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", "ref.yuv"], cwd=root)
        if (root / "ref.yuv").stat().st_size != W * H * 3 // 2 * args.frames:
            raise ValueError("reference duration mismatch")
        for gop in args.gops:
            base.gop_seconds = gop
            _, _, enc = livesrv.video_options(base, (W, H), False)
            call(ff + raw_in + ["-i", "ref.yuv", *enc, "-threads", "1", "-f", "mpeg2video", "out.m2v"], cwd=root)
            mpeg = (root / "out.m2v").read_bytes()
            packed = call([args.psvpack, "-", "-", str(FPS), "1"], mpeg + END)
            rows = parse_psv(packed, args.frames)
            call(ff + ["-threads", "1", "-f", "mpegvideo", "-i", "out.m2v", *raw_in, "-i", "ref.yuv",
                       "-filter_complex", "[0:v]settb=1/30,setpts=N[d];[1:v]settb=1/30,setpts=N[r];"
                       "[d][r]ssim=stats_file=ssim.txt:shortest=1:repeatlast=0", "-f", "null", "-"], cwd=root)
            scores = [float(x) for x in re.findall(r"\bY:([\d.]+)", (root / "ssim.txt").read_text())]
            if len(scores) != args.frames or not all(isfinite(x) and 0 <= x <= 1 for x in scores):
                raise ValueError("SSIM frame count/values mismatch")
            result.append({"scene": name, "gop_seconds": gop, "frames": args.frames,
                           "ssim_y_mean": sum(scores) / len(scores), "ssim_y_p05": sorted(scores)[ceil(.05 * len(scores))-1],
                           **transport_budget(rows),
                           **({"trace": rows} if args.trace else {})})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--psvpack", type=lambda s: str(Path(s).resolve(strict=True)), required=True)
    p.add_argument("--frames", type=int, choices=range(2, 901), metavar="2..900", default=360)
    p.add_argument("--rate", type=livesrv.parse_rate, default="4.5M")
    p.add_argument("--gops", type=livesrv.parse_gop_seconds, nargs="+", default=[10.0, 2.0, 1.0])
    p.add_argument("--scenes", choices=tuple(SCENES), nargs="+", default=list(SCENES))
    p.add_argument("--trace", action="store_true", help="include ordered [picture type, PS2V bytes] pairs")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="stim-gop-") as tmp:
        rows = benchmark(a, Path(tmp))
    version = call(["ffmpeg", "-version"]).decode().splitlines()[0]
    print(json.dumps({"ffmpeg": version, "preset": "balanced", "size": [W,H], "fps": FPS,
                      "requested_rate_bps": a.rate, "scope": "host PS2V payload before audio, UDP or retries",
                      "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
