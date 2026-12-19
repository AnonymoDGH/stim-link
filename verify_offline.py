"""Build native test helpers and run Stim Link's offline regression suites."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc", help="native C compiler for current host")
    p.add_argument("--windows-packer", type=Path, help="optional PE32+ packer for package tests (requires dist/link.elf)")
    a = p.parse_args()
    for tool in (a.cc, "ffmpeg"):
        if not shutil.which(tool):
            p.error(f"{tool} required; do not silently skip the integration tests")
    if a.windows_packer and (not a.windows_packer.is_file() or not (ROOT / "dist/link.elf").is_file()):
        p.error("--windows-packer needs an existing PE32+ packer and dist/link.elf")
    env = os.environ.copy()
    env.pop("STIM_TEST_QSV", None)
    env.pop("STIM_TEST_PACKER", None)
    if a.windows_packer:
        env["STIM_TEST_PACKER"] = str(a.windows_packer.resolve())

    def run(title, command):
        print(f"\n== {title} ==", flush=True)
        subprocess.run(command, cwd=ROOT, env=env, timeout=300, check=True)

    opts = [a.cc, "-std=gnu99", "-O2", "-Wall", "-Wextra", "-Werror"]
    py = [sys.executable, "-B", "-m", "unittest"]
    suffix = ".exe" if os.name == "nt" else ""
    try:
        with TemporaryDirectory(prefix="stim-tests-") as tmp:
            native = Path(tmp) / ("psvpack" + suffix)
            nav = Path(tmp) / ("nav-modes" + suffix)
            modes = Path(tmp) / ("video-modes" + suffix)
            run("Build native PS2V packer", [a.cc, "-O2", "-o", native, "nuld-av/tools/psvpack.c"])
            env["STIM_TEST_NATIVE_PACKER"] = str(native)
            run("Compile live/legacy network mode fixture",
                opts + ["-DNAVNET_HOST_TEST", "-I", "nuld-av/tests/stubs", "-I", "nuld-av/include",
                        "nuld-av/src/navnet.c", "nuld-av/tests/navnet_modes.c", "-o", nav])
            run("EE network mode selection (stub SIF)", [nav])
            run("Compile console video mode fixture", opts + ["-I", "link/tests/stubs", "-I", "link",
                "link/video.c", "link/tests/video_modes.c", "-o", modes])
            run("Menu modes (stub OSD)", [modes])
            for group in ("nuld-av/tools", "link/server", "link/tools"):
                run(group, py + ["discover", "-s", group, "-v"])
            run("Packaging", py + ["test_package", "-v"])
    except (OSError, subprocess.SubprocessError) as error:
        print(f"offline verification stopped: {error}", file=sys.stderr)
        return 1
    print("Offline regressions passed; no physical PS2, Windows capture, or Quick Sync verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
