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
    for en in range(2):
        for page in range(5):
            for i in range(6 if page in (0,3) else 12 if page==1 else 1):
                sel = i if page in (0,3) else 0
                preset = i%7 if page==1 else 0
                setting = 0 if i<7 else 1 if i<10 else 2
                motion = (i-7)%3 if setting==1 else 0
                budget = (i-9)%4 if setting==2 else 0
                hz = 50 if i==8 else 0 if i==4 and page==1 else 60
                run = subprocess.run([exe, *map(str,(sel,page,preset,en,setting,motion,budget,hz))],
                                     cwd=root,capture_output=True,text=True,check=True)
                checks += 1
                if en or (page==1 and i not in (5,9)) or (page!=1 and i!=0):
                    continue
                img = render(run.stdout, root)
                name = ["menu","imagen" if i==5 else "ritmo","patron","mosaico","inicio"][page]
                img.save(OUT/f"{name}.png")
                if page in (0,1,3):
                    img.resize((640,448),Image.Resampling.BILINEAR).resize((800,450)).save(OUT/f"{name}-sd.png")
    print(f"{checks} menu states passed, atlas and VRAM checks OK")
