"""Extract shareable numeric metrics from two Stim Link host logs, without exporting raw logs."""
import argparse
import codecs
import csv
import json
from pathlib import Path
import re
import sys

NUM = r"\d+(?:\.\d+)?"
MS = rf"(?:{NUM}ms|n/a)"
QUEUE = re.compile(
    rf"live queue \(host only\): n=(\d+) p50=({NUM})ms p95=({NUM})ms p99=({NUM})ms waiting=(\d+) restarts=(\d+)$")
UDP = re.compile(
    rf"^\d{{1,3}}(?:\.\d{{1,3}}){{3}}: UDP video \(host\): new=(\d+) resent=(\d+) acked=(\d+) "
    rf"inflight=(\d+) rewind\(gap/quiet/repeat/timeout\)=(\d+)/(\d+)/(\d+)/(\d+) "
    rf"ACK age p50=({MS}) p95=({MS}) samples=(\d+)/(\d+)$")
RECOVERY = re.compile(
    rf"^live recovery \(host only\): n=(\d+) p50=({MS}) p95=({MS}) incomplete=([01])$")
CLOSE = re.compile(
    rf"^live: (\d+) pictures in ({NUM}) s \({NUM}/s\), at most (\d+) waiting .*capture started (\d+) times, "
    r"(\d+) to catch up; catch-up discarded (\d+) queued video and (\d+) queued audio units; audio queue trimmed (\d+) units$")
FIELDS = {
    "queue": ("n", "p50_ms", "p95_ms", "p99_ms", "waiting", "restarts"),
    "udp": ("new", "resent", "acked", "inflight", "gap", "quiet", "repeat", "timeout",
            "p50_ms", "p95_ms", "n", "timed"),
    "recovery": ("n", "p50_ms", "p95_ms", "incomplete"),
    "end": ("pictures", "duration_s", "peak_waiting", "starts", "restarts",
            "dropped_video", "dropped_audio", "audio_trimmed"),
}
PATTERNS = {"queue": QUEUE, "udp": UDP, "recovery": RECOVERY, "end": CLOSE}


def read_log(path):
    with path.open("rb") as f:
        bom = f.read(3)
    mode = "utf-16" if bom.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    return path.open(encoding=mode, errors="strict")


def value(s):
    if s == "n/a":
        return None
    if s.endswith("ms"):
        s = s[:-2]
    return int(s) if s.isdigit() else float(s)


def parse(lines):
    series = {kind: [] for kind in FIELDS}
    for line in lines:
        for kind, pattern in PATTERNS.items():
            m = pattern.fullmatch(line.strip())
            if m:
                series[kind].append(dict(zip(FIELDS[kind], map(value, m.groups()))))
                break
    q, u, endings = (series[kind] for kind in ("queue", "udp", "end"))
    # UDP's final record can cover a shorter interval than the previous rows;
    # retransmits and new count successful PS only, not link losses.
    n = sum(row["new"] for row in u)
    r = sum(row["resent"] for row in u)
    warnings = []
    if len(endings) != 1:
        warnings.append("expected one final source summary; incomplete or multiple sessions")
    if len(q) < 6 or len(u) < 6:
        warnings.append("too few reporting windows for a useful A/B run")
    if u and not any(row["n"] for row in u):
        warnings.append("no unretransmitted video ACK timing samples")
    summary = {"queue_windows": len(q), "udp_windows": len(u), "session_summaries": len(endings),
               "worst_queue_window_p95_ms": max((x["p95_ms"] for x in q), default=None),
               "worst_udp_window_p95_ms": max((x["p95_ms"] for x in u if x["p95_ms"] is not None), default=None),
               "resent_share_of_video_sends": r / (n + r) if n + r else None}
    return {"summary": summary, "warnings": warnings, **series}


def write_csv(runs, f):
    fields = list(dict.fromkeys(k for group in FIELDS.values() for k in group))
    writer = csv.DictWriter(f, ["run", "metric", "index", *fields], lineterminator="\n")
    writer.writeheader()
    for name, run in runs.items():
        for kind in FIELDS:
            for i, row in enumerate(run[kind], 1):
                writer.writerow({"run": name, "metric": kind, "index": i, **row})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--csv", action="store_true")
    a = p.parse_args()
    runs = {}
    for name in ("baseline", "candidate"):
        try:
            with read_log(getattr(a, name)) as log:
                runs[name] = parse(log)
        except (OSError, UnicodeError):
            p.error(f"{name}: cannot read a UTF-8 or BOM-marked UTF-16 log")
        if not any(runs[name][kind] for kind in FIELDS):
            p.error(f"{name}: no recognized Stim Link metrics")
        for warning in runs[name]["warnings"]:
            print(f"{name}: {warning}", file=sys.stderr)
    notes = []
    ea, eb = (runs[k]["end"] for k in runs)
    if len(ea) == len(eb) == 1:
        small, large = sorted((ea[0]["duration_s"], eb[0]["duration_s"]))
        if large - small > max(5, small * .10):
            notes.append("run lengths differ; compare matched playback durations")
    for note in notes:
        print(f"A/B: {note}", file=sys.stderr)
    if a.csv:
        write_csv(runs, sys.stdout)
    else:
        print(json.dumps({"schema": 1, "scope": "host only; separate windows, not synchronized",
                          "comparison_warnings": notes, "runs": runs}, indent=2))


if __name__ == "__main__":
    main()
