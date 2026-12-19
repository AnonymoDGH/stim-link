#!/usr/bin/env python3
"""Offline GS allocation planner for Stim Link's current menu and playback modes."""

import argparse
from dataclasses import dataclass

VRAM = 4 * 1024 * 1024
PAGE = 8192
BLOCK = 256
MODES = {"480i": (640, 448), "576i": (640, 512), "720p": (1280, 720)}
CANARY = "480p-estimate"  # estimate only, not a selectable video mode


def up(n, alignment):
    return (n + alignment - 1) // alignment * alignment


def full_pages(w, h, depth):
    # GS local-memory page dimensions, not linear transfer byte counts.
    page_w, page_h = {32: (64, 32), 24: (64, 32), 16: (64, 64),
                      8: (128, 64), 4: (128, 128)}[depth]
    return up(w, page_w) // page_w * (up(h, page_h) // page_h) * PAGE


@dataclass
class Reservation:
    name: str
    start: int
    end: int


class Pool:
    def __init__(self, capacity=VRAM):
        self.lo, self.hi = 0, capacity
        self.items = []

    @property
    def free(self):
        return self.hi - self.lo

    def reserve(self, name, size, alignment=PAGE, top=False):
        if top:
            start = (self.hi - size) // alignment * alignment
            end = self.hi
        else:
            start = up(self.lo, alignment)
            end = start + size
        if start < self.lo or end > self.hi:
            raise MemoryError("%s: %d bytes requested, %d bytes free before alignment" %
                              (name, size, self.free))
        if top:
            self.hi = start
        else:
            self.lo = end
        self.items.append(Reservation(name, start, end))


def plan(mode, stage, capacity=VRAM):
    w, h = MODES[mode] if mode != CANARY else (640, 448)  # coded pixels for canary
    fb_h = 480 if mode == CANARY else h
    fb_w = 720 if mode == CANARY else w  # GS pages round this to a 768 pixel pitch
    hd = mode == "720p"
    p = Pool(capacity)

    def image(name, width, height, depth):
        p.reserve(name, full_pages(width, height, depth))

    def palette(name, entries):
        # graph_vram_allocate aligns its allocation's size (CLUTs are 256 B blocks).
        p.reserve(name, up(entries * 4, BLOCK), BLOCK, top=stage == "menu")

    if stage == "menu":
        # link/gfx.c gfx_init, plus the baked atlas sizes in font_data.c and ui_data.h.
        for i in range(2):
            image("framebuffer%d" % i, fb_w, fb_h, 16 if hd else 32)
        image("cover / splash slot", 256, 128, 16)
        image("font atlas", 512, 512, 4)
        palette("font CLUT", 16)
        image("UI atlas", 256, 256, 4)
        palette("UI CLUT", 16)
        image("glow", 64, 64, 8)
        palette("glow CLUT", 256)
        for name in ("optional mesh color", "optional mesh Z"):
            try:
                p.reserve(name, PAGE)
            except MemoryError:
                break
    else:
        # nuld-av/src/nav.c: exactly one full CT32 framebuffer at 720p, or two in SD.
        for i in range(1 if hd else 2):
            image("framebuffer%d" % i, fb_w, fb_h, 32)
        image("Y texture", 640, 128 if hd else h, 8)
        ch_w, ch_h = (640, 64) if hd else (w // 2, up(h // 2, 64))
        for n in ("Cb", "Cr"):
            image(n + " texture", ch_w, ch_h, 8)
        for i in range(5):
            palette("video CLUT%d" % i, 256)
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=(*MODES, CANARY), help="default: all current modes; 480p-estimate is prospective only")
    parser.add_argument("--stage", choices=("menu", "playback"), help="default: both stages")
    parser.add_argument("--detail", action="store_true", help="show estimated byte ranges")
    args = parser.parse_args()
    valid = True
    for mode in (args.mode,) if args.mode else MODES:
        for stage in (args.stage,) if args.stage else ("menu", "playback"):
            try:
                p = plan(mode, stage)
            except MemoryError as error:
                print("%s %-8s ERROR: %s" % (mode, stage, error))
                valid = False
                continue
            print("%s %-8s %7.2f KiB used / %7.2f KiB free" %
                  (mode, stage, (VRAM - p.free) / 1024, p.free / 1024))
            if args.detail:
                for block in p.items:
                    print("  %06x..%06x  %s" % (block.start, block.end - 1, block.name))
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
