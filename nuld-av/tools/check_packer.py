"""Headless check of Stim Link's packaged MPEG-2 -> PS2V video packer."""

import os
from pathlib import Path
import struct
import subprocess

WIDTH, HEIGHT, FPS, FRAMES = 64, 48, 30, 6
TIMEOUT = 12  # seconds per child process; no capture or hardware devices involved
SEQ_START, SEQ_END = b"\x00\x00\x01\xb3", b"\x00\x00\x01\xb7"
CHUNK = struct.Struct("<4sI")
PICTURE = struct.Struct("<IIHBBI")
PREAMBLE = f"psv 999999999 {FPS} 1 {WIDTH} {HEIGHT}\n".encode("ascii").ljust(64, b"\0")


def _run(label, args, data=None):
    try:
        result = subprocess.run(args, input=data, capture_output=True, timeout=TIMEOUT)
    except FileNotFoundError as exc:
        message = "FFmpeg is not on PATH" if label == "FFmpeg" else "the selected psvpack could not be found"
        raise RuntimeError(message) from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{label} did not finish within {TIMEOUT} seconds") from exc
    except OSError as exc:
        raise RuntimeError(f"could not start {label}: {exc}") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
        # Windows may fail before producing any stderr (e.g. missing CRT).
        suffix = ": " + detail[-1][-240:] if detail else ""
        raise RuntimeError(f"{label} failed (exit code {result.returncode}){suffix}")
    return result.stdout


def picture_types(wire):
    """Validate complete streaming V/P units against this fixed fixture."""
    if wire[:64] != PREAMBLE:
        raise ValueError("unexpected PS2V stream header (missing, truncated or incompatible)")
    offset, types = 64, []
    for index in range(1, FRAMES + 1):
        if len(wire) - offset < 2 * CHUNK.size + PICTURE.size:
            raise ValueError(f"truncated PS2V picture {index}")
        tag, size = CHUNK.unpack_from(wire, offset)
        start = offset + CHUNK.size
        pad = start + size
        end = pad + CHUNK.size
        if tag != b"V\0\0\0" or size < PICTURE.size or end > len(wire):
            raise ValueError(f"invalid PS2V video chunk or length for picture {index}")
        ipu, side, records, kind, _flags, bdec = PICTURE.unpack_from(wire, start)
        if (size != PICTURE.size + ipu + side or ipu < 16 or ipu % 16 or side % 16
                or bdec > records or records > WIDTH * HEIGHT // 256 or side < records):
            raise ValueError(f"invalid PS2V picture lengths or record counts for picture {index}")
        if wire[pad:end] != b"P" + b"\0" * 7:
            raise ValueError(f"invalid PS2V padding for picture {index}")
        if kind not in (1, 2) or (index == 1 and kind != 1):
            raise ValueError(f"invalid PS2V picture type at picture {index}; first must be I")
        types.append(kind)
        offset = end
    if offset != len(wire):
        raise ValueError(f"unexpected data after {FRAMES} complete PS2V pictures")
    if 2 not in types:
        raise ValueError("PS2V validation did not observe a P picture")
    return types


def check_packer(tools_dir):
    """Run the shipped .exe on Windows, or a native build on other hosts."""
    packer = Path(tools_dir).resolve() / ("psvpack.exe" if os.name == "nt" else "psvpack")
    if not packer.is_file():
        hint = ("re-extract the Windows package or build psvpack.exe"
                if os.name == "nt" else "compile psvpack.c to a native psvpack beside it")
        raise RuntimeError(f"{packer.name} is missing from {packer.parent}; {hint}")
    command = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
               "-f", "lavfi", "-i", f"testsrc2=size={WIDTH}x{HEIGHT}:rate={FPS}",
               "-frames:v", str(FRAMES), "-an", "-c:v", "mpeg2video", "-pix_fmt", "yuv420p",
               "-threads", "1", "-bf", "0", "-g", str(FRAMES), "-f", "mpeg2video", "pipe:1"]
    mpeg = _run("FFmpeg", command)
    if not mpeg.startswith(SEQ_START):
        raise ValueError("FFmpeg did not produce a synthetic MPEG-2 sequence")
    # The streaming packer needs finite end-of-sequence lookahead in this probe.
    if not mpeg.endswith(SEQ_END):
        mpeg += SEQ_END
    wire = _run(packer.name, [str(packer), "-", "-", str(FPS), "1"], mpeg)
    return picture_types(wire), len(wire)
