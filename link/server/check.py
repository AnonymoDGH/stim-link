#!/usr/bin/env python3
"""Stim Link protocol test. Use a dedicated test server: starting a video session replaces the previous stream."""
import argparse
import http.client
import socket
import struct
import time


def catalogue(host, port):
    conn = http.client.HTTPConnection(host, port, timeout=12)
    try:
        conn.request("GET", "/catalog")
        r = conn.getresponse()
        if r.status != 200:
            raise RuntimeError(f"/catalog: HTTP {r.status}")
        rows = r.read().decode("utf-8").splitlines()
        if not all("\t" in row for row in rows):
            raise ValueError("incomplete catalogue")
        print(f"{len(rows)} juegos; Roblox: {any(row.startswith('roblox'+chr(9)) for row in rows)}")
    finally:
        conn.close()


def stream(host, port, size, profile, letterbox=False, frames=30, motion=0, budget=0, counter=0):
    once = time.monotonic_ns() & 0xffffffff
    tuned = motion or budget or counter
    key = f"{once:08x}" if tuned else str(once)
    option = f"p{profile}{motion}{budget + 4 * counter}" if tuned else f"q{profile}"
    request = (f"fast 1000 play {key} {size}"
               f"{' l' if letterbox else ''} {option} k10\n").encode()
    if len(request) >= 44:
        raise ValueError("request longer than netring RPC field")
    expect = count = total = audio = 0
    buf = bytearray()
    header = None
    start = time.monotonic()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.connect((host,port))
        udp.settimeout(0.15)
        udp.send(request)
        try:
            while count < frames:
                if time.monotonic() - start > 10 + frames/20:
                    raise TimeoutError(f"{size} q{profile}: {count} frames")
                try:
                    packet = udp.recv(2048)
                except socket.timeout:
                    udp.send(request if not expect else b"F"+struct.pack("<IHxxI",expect,128,0))
                    continue
                if not packet.startswith(b"PS"):
                    raise ValueError(f"unexpected packet {packet[:6]}")
                seq, = struct.unpack_from("<I",packet,2)
                if seq==expect:
                    buf.extend(packet[6:])
                    total += len(packet)-6
                    expect += 1
                udp.send(b"F"+struct.pack("<IHxxI",expect,128,int(seq>expect)))
                if header is None:
                    if len(buf)<64:
                        continue
                    header = buf[:64].split(b"\n",1)[0].decode().split()
                    del buf[:64]
                    if header[0]!="psv" or "x".join(header[4:6])!=size:
                        raise ValueError(f"wrong video format: {header}")
                while len(buf)>=8:
                    tag, length = struct.unpack_from("<cxxxI",buf)
                    if tag not in (b"A",b"V",b"P") or length>4_194_304:
                        raise ValueError(f"bad PS2V chunk: {tag!r}/{length}")
                    if len(buf)<length+8:
                        break
                    if tag==b"V":
                        ipu, side = struct.unpack_from("<II",buf,8)
                        if length != 16 + ipu + side or (ipu|side)&15:
                            raise ValueError("invalid picture size")
                        count += 1
                    elif tag==b"A":
                        audio += 1
                    del buf[:length+8]
        finally:
            udp.send(b"X")
    if motion and header[2:4] != ["50" if size == "640x512" else "60", "1"]:
        raise ValueError(f"unexpected experimental frame rate: {header}")
    print(f"{size} {option} bars={letterbox}: {count} V, {audio} A, {total} bytes, {header[2]}/{header[3]} fps")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host",default="127.0.0.1")
    ap.add_argument("--port",type=int,default=8099)
    ap.add_argument("--video",action="store_true",help="request an exclusive stream for each output and profile")
    opts = ap.parse_args()
    catalogue(opts.host,opts.port)
    if opts.video:
        for i in range(1,7):
            stream(opts.host,opts.port,"640x448",i)
        stream(opts.host,opts.port,"640x448",3,motion=1)
        stream(opts.host,opts.port,"640x448",5,motion=2,budget=1)
        stream(opts.host,opts.port,"640x448",5,motion=3,counter=1)
        stream(opts.host,opts.port,"640x448",6,motion=4,counter=1)
        stream(opts.host,opts.port,"640x512",2,True)
        stream(opts.host,opts.port,"640x512",6,True,motion=2,budget=2)
        stream(opts.host,opts.port,"1280x720",1)
        stream(opts.host,opts.port,"1280x720",1,counter=1)