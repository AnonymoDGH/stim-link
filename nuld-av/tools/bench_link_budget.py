"""Replay a synthetic GOP trace against constant host pacing budgets; no network traffic."""
import argparse
from collections import deque
import json
from math import ceil
from pathlib import Path

from bench_gop import describe
from fastsrv import PAY

AUDIO_PERIOD_MS = 24  # MPEG-1 Layer II 1152 samples @ 48 kHz
AUDIO_BYTES = 592  # 192 kbit/s MP2: 576 bytes + A/P chunk headers (already 16-byte aligned)
RATES = (("slow_nominal", 1000), ("slow_pace_floor", 1000 * 2 / 3), ("fast_nominal", 2600))


def replay(sizes, fps, pace_kib, audio, isolated):
    if not sizes or any(not isinstance(s, int) or s < 32 or s % 16 for s in sizes):
        raise ValueError("PS2V trace must contain aligned complete tagged video units")
    if not 1 <= fps <= 120 or pace_kib <= 0:
        raise ValueError("invalid cadence or pace")
    # Video arrives steadily at one complete unit per frame. The first includes
    # PS2V's once-per-stream preamble. Audio has a deterministic independent cadence.
    video = [(i * 1000 / fps, size + (64 if i == 0 else 0), True) for i, size in enumerate(sizes)]
    sound = [(i * AUDIO_PERIOD_MS, AUDIO_BYTES, False)
             for i in range(ceil(len(sizes) * 1000 / fps / AUDIO_PERIOD_MS))] if audio else []
    events = sorted(video + sound, key=lambda row: row[0])  # video first on exact ties
    finish, sent_units = 0.0, 0
    waits, completions, starts = [], [], deque()
    peak_waiting = 0
    for at, size, is_video in events:
        start = max(at, finish)
        charge = ceil(size / PAY) * PAY if isolated else size
        finish = start + 1000 * charge / (pace_kib * 1024)
        sent_units += charge
        if is_video:
            waits.append(start - at)
            completions.append(finish - at)
            while starts and starts[0] <= at:
                starts.popleft()
            if start > at:
                starts.append(start)
            peak_waiting = max(peak_waiting, len(starts))
    return {"video_wait_ms": describe(waits), "video_complete_ms": describe(completions),
            "peak_waiting_video": peak_waiting, "charged_bytes": sent_units,
            "drain_after_clip_ms": max(0, finish - len(sizes) * 1000 / fps)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path, help="JSON from bench_gop.py --trace")
    p.add_argument("--video-only", action="store_true")
    a = p.parse_args()
    src = json.loads(a.trace.read_text())
    output = []
    for row in src["rows"]:
        trace = row.get("trace")
        if not trace or len(trace) != row["frames"] or trace[0][0] != 1 or any(k not in (1, 2) for k, _ in trace):
            p.error("trace missing/inconsistent: run bench_gop.py --trace")
        for name, pace in RATES:
            for isolated in (False, True):
                output.append({"scene": row["scene"], "gop_seconds": row["gop_seconds"], "pace": name,
                               "pace_kib": pace, "mode": "isolated_units" if isolated else "ideal_fill",
                               **replay([s for _, s in trace], src["fps"], pace, not a.video_only, isolated)})
    print(json.dumps({"scope": "constant host FIFO budget; excludes ACK, retransmits, jitter and PS2/display",
                      "audio": not a.video_only, "requested_rate_bps": src["requested_rate_bps"], "rows": output}, indent=2))


if __name__ == "__main__":
    main()
