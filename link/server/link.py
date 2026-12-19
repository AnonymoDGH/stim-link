#!/usr/bin/env python3
"""Stim Link, the PC side (based on NULD Link by Daniel Noé): sends the screen to the PS2 and turns its pad into an Xbox 360 controller.

  python server/link.py                    # the desktop, 1280x720 at 30 pictures a second, 12 Mbit/s, on the GPU
  python server/link.py --grab gdigrab --encoder mpeg2video   # without an Intel GPU
  python server/link.py --title PCSX2      # one window (gdigrab title=)
  python server/link.py --region 0,0,1920x1080 --rate 16M

Video: when the PS2 (link.elf) asks on UDP 8099, ffmpeg starts capturing the screen (gdigrab, Windows) and encodes
MPEG-2 with I and P pictures; nuld-av's psvpack repacks each picture for the PS2's IPU as it leaves the encoder and
its fastsrv sends it by the network's fast path (nuld-av/tools/livesrv.py has the details). Capture starts with the
request on purpose: started earlier, gdigrab hands over every frame it missed in a burst. When the PS2 goes, it stops.
Audio: what Windows plays (WASAPI loopback of the default speakers, `pip install soundcard numpy`), MP2, in the same
stream. Without soundcard there is no audio.
Pad: UDP port 8098, 16 bytes per packet from the PS2 (link.c pad_pkt): "OLK1", sequence, buttons, lx, ly, rx, ry.
The pad needs the ViGEmBus driver (github.com/nefarius/ViGEmBus/releases) and `pip install vgamepad`; without
vgamepad the packets are counted and not applied.
Catalog (the PS2's menu), HTTP on TCP 8099: GET /catalog = one "SOURCE\tTitle" line per installed game (Roblox Player, Epic, Steam, GFN),
read from the launchers' own files at each request; GET /cover/<n> = its cover as 256x368 CT16 (RGB555, bit 15 set,
little-endian, what gfx_image draws), with a local title card if missing; GET /launch/<n> opens the catalog entry.
Needs ffmpeg in PATH and nuld-av (github.com/danielnuld/nuld-av) beside this repository, or --nuldav <its folder>,
with its tools/psvpack.exe built (tools/build_psvpack.bat there).
"""
import argparse
import base64
import io
import ipaddress
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http import HTTPStatus
from pathlib import Path

PAD = struct.Struct("<4sIHBBBBxx") # link.c pad_pkt: 16 bytes, little-endian
assert PAD.size == 16
# libpad's PAD_* bits, pressed = 1
SELECT, L3, R3, START, UP, RIGHT, DOWN, LEFT, L2, R2, L1, R1, TRIANGLE, CIRCLE, CROSS, SQUARE = (1 << i for i in range(16))
XBOX = [(CROSS, "XUSB_GAMEPAD_A"), (CIRCLE, "XUSB_GAMEPAD_B"), (SQUARE, "XUSB_GAMEPAD_X"), (TRIANGLE, "XUSB_GAMEPAD_Y"),
        (L1, "XUSB_GAMEPAD_LEFT_SHOULDER"), (R1, "XUSB_GAMEPAD_RIGHT_SHOULDER"), (SELECT, "XUSB_GAMEPAD_BACK"),
        (START, "XUSB_GAMEPAD_START"), (L3, "XUSB_GAMEPAD_LEFT_THUMB"), (R3, "XUSB_GAMEPAD_RIGHT_THUMB"),
        (UP, "XUSB_GAMEPAD_DPAD_UP"), (DOWN, "XUSB_GAMEPAD_DPAD_DOWN"), (LEFT, "XUSB_GAMEPAD_DPAD_LEFT"),
        (RIGHT, "XUSB_GAMEPAD_DPAD_RIGHT")]


def axis(v, invert=False):
    """A PS2 stick byte (0..255, 128 centre, 0 = up) to an Xbox axis (-32768..32767, positive = up).
    Deadzone and recentre: real pads often rest at 123..127 rather than exactly 128, which left the virtual
    stick slightly tilted at rest (camera/character drift in games)."""
    d = v - 128
    DEAD = 10
    if abs(d) <= DEAD:
        return 0
    if d > 0:
        x = (d - DEAD) * 32767 // (127 - DEAD)
    else:
        x = (d + DEAD) * 32767 // (128 - DEAD)
    x = max(-32768, min(32767, x))
    return -x if invert else x


def roblox_games():
    """Use the installed Player shortcut. Roblox updates change the versioned executable path."""
    if sys.platform != "win32":
        return []
    programs = "Microsoft/Windows/Start Menu/Programs/Roblox"
    for var, folder in (("APPDATA", programs), ("PROGRAMDATA", programs),
                        ("USERPROFILE", "Desktop"), ("PUBLIC", "Desktop")):
        base = os.environ.get(var)
        if base:
            shortcut = Path(base, folder, "Roblox Player.lnk")
            if shortcut.is_absolute() and shortcut.is_file():
                return [("roblox", "Roblox Player", str(shortcut), None)]
    return []


def catalog():
    """Keep the local shortcut within the PS2's first 24 slots, even with a large library."""
    installed = []
    for source in (epic_games, steam_games, gfn_games):
        try:
            installed.extend(game for game in source() if isinstance(game[1], str) and game[1].strip())
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
            print(f"link: {source.__name__}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return roblox_games() + sorted(installed, key=lambda game: game[1].casefold())


EPIC = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Epic/EpicGamesLauncher/Data")


def epic_games():
    """Installed Epic games from the launcher's manifests; names, categories and covers from its catalog cache
    (base64 JSON, keyImages). Two install lists: Data/Manifests/*.item (older launchers) and EOS's InstallHelper
    InstalledItems/*.egi (the 2026 launcher writes only these)."""
    tall, cat = {}, {}
    try:
        for it in json.loads(base64.b64decode((EPIC / "Catalog/catcache.bin").read_bytes())):
            cat[it["id"]] = it
            urls = [k["url"] for k in it.get("keyImages", []) if k.get("type") in ("DieselGameBoxTall", "OfferImageTall")]
            if urls:
                tall[it["id"]] = urls[0]
    except (OSError, ValueError):
        pass
    out, seen = [], set()
    for f in sorted((EPIC / "../../EpicOnlineServicesShared/InstallHelper/InstalledItems").glob("*.egi")):
        try:
            v = json.loads(f.read_text(encoding="utf-8"))["v4"]
        except (OSError, ValueError, KeyError):
            continue
        it = cat.get(v.get("itemId"), {})
        if v.get("state") != "Installed" or "games" not in [c.get("path") for c in it.get("categories", [])]:
            continue # downloading, or not in the catalog cache as a game
        uri = f"com.epicgames.launcher://apps/{v['sandboxId']}%3A{v['itemId']}%3A{v['artifactId']}?action=launch&silent=true"
        out.append(("EPIC", it["title"], uri, tall.get(v["itemId"])))
        seen.add(v["itemId"])
    for f in sorted((EPIC / "Manifests").glob("*.item")):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if j.get("CatalogItemId") in seen or j.get("bIsIncompleteInstall") or "games" not in j.get("AppCategories", []) or j.get("MainGameAppName", j["AppName"]) != j["AppName"]:
            continue # still downloading, a tool (Unreal), or DLC
        uri = f"com.epicgames.launcher://apps/{j['CatalogNamespace']}%3A{j['CatalogItemId']}%3A{j['AppName']}?action=launch&silent=true"
        out.append(("EPIC", j["DisplayName"], uri, tall.get(j["CatalogItemId"])))
    return out


def steam_games():
    """Installed Steam games: libraryfolders.vdf -> appmanifest_*.acf; covers from librarycache, else Steam's CDN."""
    try:
        import winreg
        root = Path(winreg.QueryValueEx(winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"), "SteamPath")[0])
        vdf = (root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except (OSError, ImportError):
        return []
    out, cache = [], root / "appcache/librarycache"
    for lib in re.findall(r'"path"\s+"([^"]+)"', vdf):
        for m in sorted(Path(lib.replace("\\\\", "\\"), "steamapps").glob("appmanifest_*.acf")):
            acf = m.read_text(encoding="utf-8", errors="replace")
            appid, name = re.search(r'"appid"\s+"(\d+)"', acf), re.search(r'"name"\s+"([^"]+)"', acf)
            if not appid or not name or appid[1] == "228980": # Steamworks Common Redistributables
                continue
            local = [p for p in (cache / f"{appid[1]}_library_600x900.jpg", cache / appid[1] / "library_600x900.jpg") if p.exists()]
            out.append(("STEAM", name[1], f"steam://rungameid/{appid[1]}",
                        local[0] if local else f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid[1]}/library_600x900.jpg"))
    return out


def gfn_games():
    """The user's GeForce NOW library, from the app's own cache of it (its "Library" panel as the service answered
    last: the app refreshes it when it opens). One entry per game with a shop chosen for it; launched through the
    app with the game's id, as the shortcuts the app makes do. Its stream is one more window to capture. Covers:
    Steam's tall one by the game's name, else the app's wide banner cropped."""
    home = Path(os.environ.get("LOCALAPPDATA", "")) / "NVIDIA Corporation/GeForceNOW"
    out, seen = [], set()

    def walk(o):
        if isinstance(o, list):
            for x in o:
                walk(x)
        elif isinstance(o, dict):
            mine = [v for v in o.get("variants") or [] if (v.get("gfn") or {}).get("library", {}).get("selected")]
            if mine and o.get("title") and o.get("id") not in seen:
                seen.add(o["id"])
                title = re.sub(r"[®™]", "", o["title"]).strip()
                route = f"#?cmsId={mine[0]['id']}&launchSource=External&shortName={title}&parentGameId={o['id']}"
                out.append(("GFN", title, [str(home / "CEF/GeForceNOW.exe"), "--url-route=" + route],
                            (o.get("images") or {}).get("HERO_IMAGE")))
            for x in o.values():
                walk(x)
    for f in sorted((home / "CefCache/Default/Service Worker/CacheStorage").glob("*/*/*_0"), key=os.path.getmtime):
        try:
            b = f.read_bytes()
            if b"requestType=panels/Library" in b[:600]:
                walk(json.JSONDecoder().raw_decode(b[b.index(b'{"data"'):].decode("utf-8", "replace"))[0])
        except (OSError, ValueError):
            pass
    return out


found = {}  # steam_cover: by name, for this run


def steam_cover(name):
    """A game's tall cover from Steam's shop by its name (the first match of its search), or None."""
    if name not in found:
        try:
            url = "https://store.steampowered.com/api/storesearch/?cc=us&l=en&term=" + urllib.parse.quote(name)
            with urllib.request.urlopen(url, timeout=2) as response:
                items = json.load(response).get("items", [])
            found[name] = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{items[0]['id']}/library_600x900.jpg" if items else None
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            return None
    return found[name]


COVER_W, COVER_H = 256, 368 # cover.h COVER_W x COVER_H, as the launcher's big cover


def c16(src):
    """A cover (URL or file) -> 256x368 CT16 bytes: cropped to fill, Lanczos, 4x4 ordered dither to RGB555."""
    from PIL import Image, ImageOps
    if str(src).startswith(("https://", "http://")):
        with urllib.request.urlopen(src, timeout=3) as response:
            data = response.read()
    else:
        data = Path(src).read_bytes()
    with Image.open(io.BytesIO(data)) as image:
        return ct16(ImageOps.fit(image.convert("RGB"), (COVER_W, COVER_H), Image.LANCZOS))


def ct16(im):
    import numpy as np
    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16 - 0.5
    v = np.clip(np.round(np.asarray(im, float) / 8 + np.tile(bayer, (COVER_H // 4, COVER_W // 4))[..., None]), 0, 31).astype(np.uint16)
    return (0x8000 | v[..., 0] | v[..., 1] << 5 | v[..., 2] << 10).astype("<u2").tobytes()


def title_card(platform, title):
    """Local artwork for games without a cover. No lookup or file on disk."""
    import textwrap
    from PIL import Image, ImageDraw, ImageFont
    accent = {"roblox": "#3864fa", "STEAM": "#177ea1", "GFN": "#467528"}.get(platform, "#6745ba")
    im = Image.new("RGB", (COVER_W, COVER_H), "#10131c")
    draw = ImageDraw.Draw(im)
    for x in range(-160, COVER_W, 48):
        draw.polygon([(x, 184), (x + 32, 184), (x + 188, 0), (x + 156, 0)], fill=accent)
    try:
        font = ImageFont.truetype("segoeuib.ttf", 29)
    except OSError:
        font = ImageFont.load_default()
    text = "\n".join(textwrap.wrap(title, width=13, max_lines=4, placeholder="..."))
    box = draw.multiline_textbbox((0, 0), text, font=font, spacing=6)
    if box[2] > box[0] and box[3] > box[1]:
        label = Image.new("L", (box[2] - box[0], box[3] - box[1]))
        ImageDraw.Draw(label).multiline_text((-box[0], -box[1]), text, font=font, fill=255, spacing=6)
        label.thumbnail((COVER_W - 36, 116), Image.LANCZOS)
        im.paste("white", (18, 206, 18 + label.width, 206 + label.height), label)
    draw.text((18, COVER_H - 30), platform.upper(), fill="#cad3ed")
    return ct16(im)


def game_cover(game):
    platform, title, _, src = game
    key = (platform, title, src)
    if key not in covers:
        # Defer network requests until the PS2 actually asks for this cover.
        tall = steam_cover(title) if platform == "GFN" and src else None
        for candidate in (tall, src):
            if not candidate:
                continue
            try:
                covers[key] = c16(candidate)
                break
            except (OSError, ValueError, SyntaxError) as e:
                print(f"link: cover {title}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        else:
            covers[key] = title_card(platform, title)
    return covers[key]


games, covers = [], {}  # indices refer to the last /catalog


def windows():
    """The visible top-level windows with a title, at least 640 wide: {handle: process id}."""
    import ctypes
    from ctypes import wintypes
    u, out = ctypes.windll.user32, {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        r, pid = wintypes.RECT(), wintypes.DWORD()
        if u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) and u.GetWindowRect(h, ctypes.byref(r)) and r.right - r.left >= 640:
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            out[h] = pid.value
        return True
    u.EnumWindows(each, 0)
    return out


def exe(pid):
    """A process's program name, lower case; "" if it can't be asked."""
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint)]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h, b, n = k.OpenProcess(0x1000, False, pid), ctypes.create_unicode_buffer(520), ctypes.c_uint(520)
    if not h:
        return ""
    k.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(n))
    k.CloseHandle(h)
    return os.path.basename(b.value).lower()


def to_front(before, seconds=120, player_only=False):
    """A game launched from here opens behind whatever has the keyboard: Windows gives the foreground only to what
    the user started. For two minutes, each new window (the splash, then the game) is brought to the front; not the
    launchers' own. A tap of Alt first: it is what lets a background process call SetForegroundWindow."""
    import ctypes
    u = ctypes.windll.user32
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(0.5)
        for h, pid in windows().items():
            if h in before:
                continue
            program = exe(pid)
            if player_only and program != "robloxplayerbeta.exe":
                continue
            if not program.startswith(("epicgameslauncher", "steam", "explorer")):
                before[h] = pid
                u.keybd_event(0x12, 0, 0, 0), u.keybd_event(0x12, 0, 2, 0)
                if u.IsIconic(h):
                    u.ShowWindow(h, 9)
                u.SetForegroundWindow(h)
                print(f"link: {program} to the front", flush=True)
                if player_only:
                    return


def reply(c, code, body=b""):
    head = f"HTTP/1.1 {code} {HTTPStatus(code).phrase}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    c.sendall(head.encode() + body)


def launch(game):
    platform, title, how, _ = game
    print(f"link: launching {title}", flush=True)
    before = windows()
    if platform in ("GFN", "roblox"):  # the app may already have a window
        target = "geforcenow" if platform == "GFN" else "robloxplayerbeta.exe"
        others = {h: p for h, p in before.items() if not exe(p).startswith(target)}
        if platform == "roblox" and len(others) != len(before):
            # Keep the existing session instead of starting Player again.
            threading.Thread(target=to_front, args=(others,), kwargs={"player_only": True}, daemon=True).start()
            return
        before = others
    if isinstance(how, list):
        subprocess.Popen(how)
    else:
        os.startfile(how)
    threading.Thread(target=to_front, args=(before,), kwargs={"player_only": platform == "roblox"}, daemon=True).start()


def small(c, path):
    """The menu's requests: /catalog, /cover/<n>, /launch/<n>. One answer, then the connection closes."""
    global games
    body, code = b"", 200
    try:
        if path == "/catalog":
            games = catalog()
            body = "".join(f"{src}\t{' '.join(name.split())}\n" for src, name, _, _ in games).encode("utf-8")
            print(f"link: catalog, {len(games)} games", flush=True)
        elif path == "/cover/pc":  # the desktop's card: this PC's wallpaper
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as key:
                    wall = winreg.QueryValueEx(key, "WallPaper")[0]
                body = c16(wall)
            except (ImportError, OSError, ValueError, SyntaxError):
                code = 404  # no wallpaper: let the console draw its localized Desktop card
        elif m := re.fullmatch(r"/(cover|launch)/([0-9]{1,9})", path):
            index = int(m[2])
            if index >= len(games):
                code = 404
            elif m[1] == "cover":
                body = game_cover(games[index])
            else:
                launch(games[index])
        else:
            code = 404
    except Exception as e:
        print(f"link: {path}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        body, code = b"", 500
    reply(c, code, body)


def request(c):
    """Read one complete, bounded request before acting on it."""
    req = bytearray()
    while b"\r\n\r\n" not in req:
        if len(req) >= 8192:
            return reply(c, 431)
        data = c.recv(min(1024, 8192 - len(req)))
        if not data:
            return reply(c, 400)
        req.extend(data)
    parts = req.partition(b"\r\n")[0].split()
    if len(parts) != 3 or parts[2] not in (b"HTTP/1.0", b"HTTP/1.1"):
        return reply(c, 400)
    if parts[0] != b"GET":
        return reply(c, 405)
    small(c, parts[1].decode("latin-1"))


def serve(a):
    """The menu's requests, one connection each."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform != "win32": # on Windows SO_REUSEADDR lets two listeners share the port and steal connections
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", a.port))
    srv.listen(4)
    print(f"link: waiting for the PS2 on {a.port} (menu: TCP, video: UDP) and udp {a.pad_port} (pad)", flush=True)
    while True:
        c, peer = srv.accept()
        with c:
            if a.client and peer[0] != a.client:
                continue
            c.settimeout(5)
            try:
                request(c)
            except OSError:
                pass  # the menu client disconnected or timed out


def pad_server(a, stats):
    try:
        import vgamepad as vg
        pad, B = vg.VX360Gamepad(), vg.XUSB_BUTTON
    except Exception as e: # not installed, or no ViGEmBus driver
        print(f"link: pad not applied ({e}); pip install vgamepad and the ViGEmBus driver", file=sys.stderr)
        pad = B = None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("0.0.0.0", a.pad_port))
        receive_pad(s, stats, pad, B, a.client)


PAD_TIMEOUT = 0.25  # ~15 missed reports at 60 Hz


def receive_pad(s, stats, pad, B, allowed_ip=None):
    """Only a fresh OLK1 report can extend the deadline, even if the socket never goes idle."""
    last_seq = None
    deadline = 0
    try:
        while True:
            now = time.monotonic()
            if last_seq is not None and now >= deadline:
                if pad:
                    pad.reset()
                    pad.update()
                last_seq = None  # a rebooted PS2 starts over at sequence zero
            s.settimeout(deadline - now if last_seq is not None else 1.0)
            try:
                data, addr = s.recvfrom(65535)  # Windows raises WSAEMSGSIZE for truncated datagrams
            except (socket.timeout, ConnectionResetError):
                continue
            if allowed_ip and addr[0] != allowed_ip:
                continue
            if len(data) != PAD.size or data[:4] != b"OLK1":
                stats["bad"] += 1
                continue
            _, seq, btn, lx, ly, rx, ry = PAD.unpack(data)
            if last_seq is not None:
                delta = (seq - last_seq) & 0xFFFFFFFF
                if not 0 < delta < 0x80000000:  # duplicate or late: never undo a release
                    stats["bad"] += 1
                    continue
                stats["lost"] += delta - 1
            stats["pkts"] += 1
            last_seq, deadline = seq, time.monotonic() + PAD_TIMEOUT
            if not pad:
                continue
            for bit, name in XBOX:
                (pad.press_button if btn & bit else pad.release_button)(button=getattr(B, name))
            pad.left_trigger(value=255 if btn & L2 else 0)
            pad.right_trigger(value=255 if btn & R2 else 0)
            pad.left_joystick(x_value=axis(lx), y_value=axis(ly, True))
            pad.right_joystick(x_value=axis(rx), y_value=axis(ry, True))
            pad.update()
    finally:
        if pad and last_seq is not None:
            pad.reset()
            pad.update()


def report(stats):
    last = 0
    while True:
        time.sleep(5)
        n = stats["pkts"]
        print(f"link: pad {(n - last) / 5:.0f} packets/s, {stats['lost']} lost, {stats['bad']} bad", flush=True)
        last = n


PICTURES = {"q1": "balanced", "q2": "detail", "q3": "smooth", "q4": "classic",
            "q5": "composite", "q6": "adaptive"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nuldav", default=str(Path(__file__).resolve().parents[2] / "nuld-av"), help="the nuld-av folder")
    ap.add_argument("--client", type=lambda value: str(ipaddress.IPv4Address(value)),
                    help="only accept menu, pad and video requests from this PS2 IPv4 address")
    ap.add_argument("--port", type=int, default=8099, help="the PS2's menu (TCP) and video (UDP) port")
    ap.add_argument("--pad-port", type=int, default=8098, help="UDP port the PS2 sends the pad to")
    ap.add_argument("--no-audio", dest="audio", action="store_false", help="video only")
    ap.add_argument("--picture", choices=list(PICTURES.values()), default="balanced",
                    help="video picture preset (default: balanced)")
    ap.add_argument("--no-letterbox", action="store_true", help="ignore the PS2's 4:3 flag (16:9 TV set to Full)")
    checks = ap.add_mutually_exclusive_group()
    checks.add_argument("--check-video", nargs="?", const="1280x720",
                        choices=("1280x720", "640x448", "640x512"),
                        help="capture/encode one video frame without starting the server (optional output size)")
    checks.add_argument("--check-packer", action="store_true",
                        help="verify psvpack with synthetic video; no desktop capture, audio or connection")
    a, rest = ap.parse_known_args()
    tools = Path(a.nuldav) / "tools"
    sys.path.insert(0, str(tools))
    if a.check_packer:
        if rest:
            ap.error("unrecognized arguments for --check-packer: " + " ".join(rest))
        try:
            from check_packer import check_packer
        except ImportError:
            ap.error("--check-packer requires the bundled nuld-av/tools/check_packer.py")
        try:
            types, nbytes = check_packer(tools)
        except (RuntimeError, ValueError) as exc:
            ap.exit(1, f"link: packer preflight failed: {exc}\n")
        print(f"link: packer preflight OK: {len(types)} synthetic PS2V pictures "
              f"({types.count(1)} I / {types.count(2)} P, {nbytes} bytes). "
              "No desktop capture, audio or PS2 connection tested.", flush=True)
        return
    try:
        import fastsrv
        import livesrv
    except ImportError:
        sys.exit(f"link: nuld-av's tools are not in {a.nuldav} (github.com/danielnuld/nuld-av; --nuldav <folder>)")
    live = argparse.ArgumentParser()
    livesrv.add_args(live) # --rate, --fps, --title, --region, --grab, --encoder, --audio-rate
    # the GPU captures, scales and encodes (Desktop Duplication, Quick Sync): what a game leaves of the CPU is not
    # enough for gdigrab and the software encoder (console tests with Fortnite, 2026-11-15/16)
    live.set_defaults(grab="ddagrab", encoder="mpeg2_qsv", fps=None)
    v = live.parse_args(rest)
    if getattr(v, "title", None) or getattr(v, "region", None):
        v.grab = "gdigrab"
    if a.check_video:
        if not hasattr(livesrv, "check_capture"):
            ap.error("--check-video requires the bundled nuld-av tools")
        size = tuple(map(int, a.check_video.split("x")))
        v.picture = a.picture
        v.fps = v.fps or (25 if size == (640, 512) else 30)
        try:
            livesrv.check_capture(v, size)
        except (RuntimeError, ValueError) as exc:
            hint = ""
            if v.grab != "gdigrab" or v.encoder != "mpeg2video":
                hint = "\nTry --grab gdigrab --encoder mpeg2video and check that the game window is visible."
            ap.exit(1, f"link: video preflight failed ({v.grab} / {v.encoder}): {exc}{hint}\n")
        print(f"link: captured and encoded one MPEG-2 picture: {a.check_video} at {v.fps} fps "
              f"({v.grab} / {v.encoder}). No PS2 connection or audio tested.", flush=True)
        return
    v.audio = a.audio
    if v.audio:
        try:
            import soundcard # noqa: F401 (livesrv.audio_feed)
        except ImportError:
            print("link: no audio (pip install soundcard numpy)", file=sys.stderr)
            v.audio = False
    stats = {"pkts": 0, "lost": 0, "bad": 0}
    threading.Thread(target=pad_server, args=(a, stats), daemon=True).start()
    threading.Thread(target=report, args=(stats,), daemon=True).start()

    def make_live(what):
        """One stream per PS2 request. "play [once] [WxH] [l] [q1..q6 | pXYZ] [k5..k25]": Stim Link asks for 640x448 / 640x512 on SD
        outputs and adds l for 4:3 TVs; an older PS2 (or none of those tokens) gets 1280x720 as before."""
        vv = argparse.Namespace(**vars(v))
        vv.picture = a.picture
        vv.size, vv.letterbox = (1280, 720), False
        motion = budget = counter = 0
        pace = None
        for tok in what.split()[1:]:
            m = re.fullmatch(r"(\d+)x(\d+)", tok)
            if m:
                sz = (int(m[1]), int(m[2]))
                if sz in ((1280, 720), (640, 448), (640, 512)):
                    vv.size = sz
            elif re.fullmatch(r"k[0-9]{1,2}", tok) and 5 <= int(tok[1:]) <= 25:
                # Leave bandwidth for PS2V overhead, audio, retries and pad traffic.
                pace = int(tok[1:])
            elif re.fullmatch(r"p[0-6][0-4][0-7]", tok):
                # Compact RPC option: preset, motion (0 normal, 1 direct, 2 blend x2,
                # 3 blend x3 NTSC, 4 selective x2), budget 0..3 in the low two bits of
                # the last digit and the FPS-counter flag in bit 2. p000 keeps host settings.
                vv.picture = PICTURES.get("q" + tok[1], a.picture)
                motion, rest_bits = int(tok[2]), int(tok[3])
                budget, counter = rest_bits & 3, rest_bits >> 2
            elif tok in PICTURES:
                vv.picture = PICTURES[tok]
            elif tok == "l":
                vv.letterbox = True
        # PAL fields arrive at 50 Hz: two fields per picture at 25 fps.
        sd = vv.size[0] == 640
        base = 25 if vv.size == (640, 512) else 30
        vv.fps = getattr(v, "fps", None) or base
        vv.interpolate = False
        vv.interp_step = 2
        vv.scene = 7.0
        vv.budget = budget
        vv.boost = sd and budget == 1
        vv.overlay = bool(counter) or bool(getattr(v, "fps_counter", False))
        fixed = getattr(v, "fps", None)
        if sd and motion and not fixed:
            if motion == 1:
                vv.fps = 2 * base
            elif motion in (2, 4):
                vv.fps = 2 * base
                vv.interpolate = True
                if motion == 4:
                    vv.scene = 3.0
            elif motion == 3 and base == 30:
                vv.fps = 2 * base  # 60 output, 20 real captures per second
                vv.interpolate = True
                vv.interp_step = 3
        if pace:
            vv.rate = min(vv.rate, pace * (620_000 if vv.boost else 550_000))
        if sd and budget >= 2:
            vv.rate = min(vv.rate, 4_500_000 if budget == 2 else 3_500_000)
        if a.no_letterbox:
            vv.letterbox = False
        tag = ""
        if vv.interpolate:
            selective = ", selective" if motion == 4 else ""
            tag = f" (temporal x{vv.interp_step}{selective})"
        elif sd and motion == 1 and not fixed:
            tag = " (direct capture)"
        if vv.overlay:
            tag += " + FPS counter"
        print(f"link: video {vv.size[0]}x{vv.size[1]}{' letterbox' if vv.letterbox else ''} {vv.picture} "
              f"{vv.fps} fps{tag}", flush=True)
        return livesrv.Live(vv)

    transport = {"transport_stats": True} if getattr(v, "transport_stats", False) else {}
    fastsrv.serve(a.port, make_live, "link video", allowed_ip=a.client,
                  **transport)
    try:
        serve(a)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
