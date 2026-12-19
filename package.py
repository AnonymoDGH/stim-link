"""Package the Windows host + USB app in dist/Stim Link. Requires a built ELF, MinGW and Git."""
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "dist"
APP = OUT / "Stim Link"


def copy(src, dest=None):
    dst = APP / (dest or src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT/src, dst)


def main():
    if APP.exists():
        if not (APP / "link/server/link.py").is_file():
            raise SystemExit("Unexpected content in dist/Stim Link")
        shutil.rmtree(APP)
    for src in ("link/server/link.py", "link/server/check.py", "link/LICENSE", "nuld-av/LICENSE",
                "nuld-av/LICENSE-AFL-2.0", "nuld-av/tools/fastsrv.py", "nuld-av/tools/livesrv.py",
                "README.md", "Iniciar.bat", "config.example.ini"):
        copy(src)
    for file in (ROOT/"docs/readme").glob("*.png"):
        copy(file.relative_to(ROOT))
    for file in (ROOT/"link/tools/fonts").glob("*OFL.txt"):
        copy(file.relative_to(ROOT))
    copy("link/tools/fonts/IBMPlexMono-Medium.ttf")
    copy("dist/link.elf","PS2/APPS/StimLink/link.elf")
    copy("link/title.cfg","PS2/APPS/StimLink/title.cfg")
    for img in ("menu-sd","imagen","patron","inicio","mosaico-sd","ritmo-sd",
                "ritmo-x3","ritmo-x3-sd","ritmo-selectiva","ritmo-selectiva-sd","contador","contador-sd"):
        copy(f"dist/{img}.png",f"preview/{img}.png")
    subprocess.run(["gcc","-O2","-Wall","-static","-Wl,--no-insert-timestamp","-o",APP/"nuld-av/tools/psvpack.exe",
                    ROOT/"nuld-av/tools/psvpack.c"],check=True)
    # Only tracked sources. Do not bundle a local config, covers, captured frames, the Git directory or logs.
    tracked = subprocess.check_output(["git","ls-files","-z"],cwd=ROOT).decode().split("\0")
    with zipfile.ZipFile(APP/"Fuentes.zip","w",zipfile.ZIP_DEFLATED) as z:
        for name in filter(None,tracked):
            z.write(ROOT/name,"Stim Link/"+name)
        for name in ("package.py","link/menu.c","nuld-av/tools/psvpack.c","link/server/link.py"):
            z.getinfo("Stim Link/"+name)
    with zipfile.ZipFile(OUT/"Stim-Link.zip","w",zipfile.ZIP_DEFLATED) as z:
        for file in sorted(APP.rglob("*")):
            if file.is_file():
                z.write(file,file.relative_to(OUT))
    print(OUT/"Stim-Link.zip")


if __name__=="__main__":
    main()