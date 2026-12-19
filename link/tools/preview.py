"""Render the real menu draw list for layout tests. Approximation of GS blending, not a console capture."""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

LINK = Path(__file__).resolve().parents[1]
OUT = LINK.parent / "dist"
OUT.mkdir(exist_ok=True)


def atlas(path, width):
    raw = path.read_bytes()
    buf = bytearray(len(raw)*2)
    buf[::2] = bytes((v & 15)*17 for v in raw)
    buf[1::2] = bytes((v >> 4)*17 for v in raw)
    return Image.frombytes("L", (width, len(buf)//width), bytes(buf))


def render(trace, root):
    textures = {"glyph": atlas(root/"font.bin", 512), "icon": atlas(root/"ui.bin", 256),
                "glow": Image.frombytes("L", (64, 64), (root/"glow.bin").read_bytes())}
    im = Image.new("RGB", (1280, 720))
    for row in trace.splitlines():
        kind, *values = row.split()
        data = list(map(int, values))
        if kind == "line":
            w, c, a, *xy = data
            layer = im.copy()
            ImageDraw.Draw(layer).line(xy, fill=f"#{c:06x}", width=w, joint="curve")
            im = Image.blend(im, layer, a/128)
            continue
        x, y, w, h, a, b, opacity, *p = data
        tile = Image.frombytes("RGB", (1, 2), a.to_bytes(3,"big")+b.to_bytes(3,"big")).resize((w,h),Image.Resampling.BILINEAR)
        if kind in textures:
            mask = textures[kind]
            if p:
                u, v, du, dv = p
                mask = mask.crop((u,v,u+du,v+dv))
            mask = mask.resize((w,h),Image.Resampling.BILINEAR)
        else:
            mask = Image.new("L",(w,h))
            ImageDraw.Draw(mask).rounded_rectangle((0,0,w-1,h-1),p[0],fill=255)
        im.paste(tile,(x,y),mask.point(lambda v:round(v*opacity/128)))
    return im


with tempfile.TemporaryDirectory() as t:
    root = Path(t)
    exe = root/"menu-check.exe"
    subprocess.run(["gcc","-std=c99","-O2",LINK/"tools/menu_trace.c",LINK/"menu.c","-lm","-o",exe],check=True)
    checks = 0
    def save(img, name):
        img.save(OUT/f"{name}.png")
        img.resize((640,448),Image.Resampling.BILINEAR).resize((800,450)).save(OUT/f"{name}-sd.png")

    def shot(en, sel, page, preset=0, setting=0, motion=0, budget=0, hz=60, counter=0):
        global checks
        run = subprocess.run([exe, *map(str,(sel,page,preset,en,setting,motion,budget,hz,counter))],
                             cwd=root,capture_output=True,text=True,check=True)
        checks += 1
        return run.stdout

    for en in range(2):
        for i in range(6):
            trace = shot(en,i,0)
            if en == 0 and i == 0:
                save(render(trace,root),"menu")
        for i in range(6):
            trace = shot(en,i,3)
            if en == 0 and i == 0:
                save(render(trace,root),"mosaico")
        for preset in range(7):
            trace = shot(en,0,1,preset=preset)
            if en == 0 and preset == 5:
                save(render(trace,root),"imagen")
        # All five frame-rate modes at vertical rate, and the four NTSC modes
        # that also make sense at PAL's 50 fields/s (x3 is not offered there).
        for motion in range(5):
            trace = shot(en,0,1,setting=1,motion=motion)
            if en == 0 and motion in (2,3,4):
                save(render(trace,root),{2:"ritmo",3:"ritmo-x3",4:"ritmo-selectiva"}[motion])
        for motion in (0,1,2,4):
            shot(en,0,1,setting=1,motion=motion,hz=50)
        for budget in range(4):
            shot(en,0,1,setting=2,budget=budget)
        for counter in (0,1):
            trace = shot(en,0,1,setting=3,counter=counter)
            if en == 0 and counter:
                save(render(trace,root),"contador")
        # HD has only the profile and FPS counter rows; rows 1 and 2 are SD only.
        shot(en,0,1,setting=0,hz=0)
        shot(en,0,1,setting=3,hz=0,counter=1)
        for page,name in ((2,"patron"),(4,"inicio")):
            trace = shot(en,0,page)
            if en == 0:
                save(render(trace,root),name)
    print(f"{checks} menu states passed, atlas and VRAM checks OK")
