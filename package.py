"""Package the Windows host and the PS2 USB app from a built Stim Link checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "dist"
APP_NAME = "Stim Link"
PREVIEWS = ("menu-sd", "imagen", "patron", "inicio", "mosaico-sd", "ritmo-sd", "ritmo-x3",
            "ritmo-x3-sd", "ritmo-selectiva", "ritmo-selectiva-sd", "contador", "contador-sd")


def validate_packer(path):
    """Validate the file kind, not that it can execute or that its origin is trusted."""
    with path.open("rb") as f:
        header = f.read(64)
        if len(header) != 64 or not header.startswith(b"MZ"):
            raise ValueError("psvpack must be a Windows x64 PE executable, not a native ELF")
        f.seek(struct.unpack_from("<I", header, 60)[0])
        pe = f.read(26)
        if len(pe) != 26 or pe[:6] != b"PE\0\0\x64\x86" or pe[24:26] != b"\x0b\x02":
            raise ValueError("psvpack must be PE32+ for Windows x64")
        flags, = struct.unpack_from("<H", pe, 22)
        if not flags & 2 or flags & 0x2000:
            raise ValueError("psvpack must be a Windows executable, not an object or DLL")


def copy(src, app, dest=None):
    dst = app / (dest or src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / src, dst)


def package(app, packer, cc):
    for src in ("link/server/link.py", "link/server/check.py", "link/LICENSE", "nuld-av/LICENSE",
                "nuld-av/LICENSE-AFL-2.0", "nuld-av/tools/fastsrv.py", "nuld-av/tools/livesrv.py",
                "nuld-av/tools/export_ab.py", "nuld-av/tools/check_packer.py", "README.md", "Iniciar.bat", "config.example.ini"):
        copy(src, app)
    for pattern in ("docs/readme/*.png", "docs/*.md", "link/tools/fonts/*OFL.txt"):
        for file in ROOT.glob(pattern):
            copy(file.relative_to(ROOT), app)
    copy("link/tools/fonts/IBMPlexMono-Medium.ttf", app)
    copy("dist/link.elf", app, "PS2/APPS/StimLink/link.elf")
    copy("link/title.cfg", app, "PS2/APPS/StimLink/title.cfg")
    for img in PREVIEWS:
        generated = OUT / f"{img}.png"
        if generated.is_file():
            copy(generated, app, f"preview/{img}.png")
    target = app / "nuld-av/tools/psvpack.exe"
    if packer:
        validate_packer(packer)
        shutil.copyfile(packer, target)
    else:
        subprocess.run([cc, "-O2", "-Wall", "-static", "-Wl,--no-insert-timestamp", "-o",
                        target, ROOT / "nuld-av/tools/psvpack.c"], check=True)
    validate_packer(target)
    # Only files tracked by Git, as they stand in the working tree.
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    with zipfile.ZipFile(app / "Fuentes.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(filter(None, tracked)):
            z.write(ROOT / name, f"{APP_NAME}/{name}")
        for name in ("package.py", "link/menu.c", "nuld-av/tools/psvpack.c", "link/server/link.py"):
            z.getinfo(f"{APP_NAME}/{name}")


def write_manifest(app):
    head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=ROOT).returncode
    if dirty not in (0, 1):
        raise ValueError("unable to determine tracked source status")
    files = {}
    for name in ("PS2/APPS/StimLink/link.elf", "nuld-av/tools/psvpack.exe", "Fuentes.zip"):
        blob = (app / name).read_bytes()
        files[name] = {"sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}
    manifest = {"schema": 1, "source_head": head, "tracked_source_changes": bool(dirty), "files": files,
                "qualification": "experimental; binary hashes identify packaged bytes, not hardware compatibility"}
    (app / "BUILD-INFO.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")



def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="x86_64-w64-mingw32-gcc",
                   help="Windows x64 compiler executable (under native MinGW use --cc gcc)")
    p.add_argument("--packer", type=Path, help="use a prebuilt Windows x64 psvpack instead")
    a = p.parse_args()
    if not (OUT / "link.elf").is_file():
        p.error("dist/link.elf is missing; run sh build.sh with PS2DEV first")
    final = OUT / "Stim-Link.zip"
    try:
        with tempfile.TemporaryDirectory(prefix=".stim-package-", dir=OUT) as work:
            work = Path(work)
            app = work / APP_NAME
            package(app, a.packer, a.cc)
            write_manifest(app)
            pending = work / final.name
            with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as z:
                for file in sorted(app.rglob("*")):
                    if file.is_file():
                        z.write(file, file.relative_to(work))
            with zipfile.ZipFile(pending) as z:
                if z.testzip() is not None:
                    raise ValueError("distribution ZIP CRC check failed")
            pending.replace(final)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        p.exit(1, f"package: {error}\n")
    print(final)


if __name__ == "__main__":
    main()
