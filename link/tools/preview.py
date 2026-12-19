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
        for page in range(4):
            for i in range(6 if page==0 else 5 if page==1 else 1):
                run = subprocess.run([exe,str(i if page==0 else 0),str(page),str(i if page==1 else 0),str(en)],
                                     cwd=root,capture_output=True,text=True,check=True)
                checks += 1
                if not en and i==(2 if page==1 else 0):
                    img = render(run.stdout, root)
                    name = ["menu","imagen","patron","inicio"][page]
                    img.save(OUT/f"{name}.png")
                    if page==0:
                        img.resize((640,448),Image.Resampling.BILINEAR).resize((800,450)).save(OUT/"menu-sd.png")
    print(f"{checks} menu states passed, atlas and VRAM checks OK")