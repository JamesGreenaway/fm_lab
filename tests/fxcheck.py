#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""The FX controls and page navigation, in pixels.

    python3 tests/fxcheck.py build/host/fx

A tap gives the four mixes, HOME takes them off, and a hold opens the effects page.
"""
import sys, os

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build", "host")
if len(sys.argv) > 1:
    D = sys.argv[1]
BANNER_Y = (18, 50)                     # HOME's banner, which says what the knobs have become
LEG_Y = (208, 222)
TITLE_Y = (18, 44)                      # the banner's big line, without what a button just said                      # what the four knobs are, under the four knobs
ALG_Y = (64, 200)                       # the diagram's room on HOME
bad = 0


def ok(name, good, detail=""):
    global bad
    if not good:
        bad += 1
    print("%-54s %s    %s" % (name, "ok  " if good else "WRONG", detail))


def ppm(ms):
    with open(os.path.join(D, "fx-%d.ppm" % ms), "rb") as f:
        d = f.read()
    return d[-240 * 240 * 3:]


def band(ms, ys):
    return ppm(ms)[ys[0] * 240 * 3:ys[1] * 240 * 3]


# ---- FX
ok("a tap of FX: a banner and the effect's knobs, over the same diagram",
   band(12600, BANNER_Y) != band(400, BANNER_Y) and band(12600, LEG_Y) != band(400, LEG_Y)
   and band(12600, ALG_Y) == band(400, ALG_Y))
ok("..all four at once, so a second tap changes nothing", band(13000, TITLE_Y) == band(12600, TITLE_Y)
   and band(13000, LEG_Y) == band(12600, LEG_Y))
ok("..and nor does SELECT", band(13400, TITLE_Y) == band(12600, TITLE_Y)
   and band(13400, LEG_Y) == band(12600, LEG_Y))
ok("..and HOME puts the knobs back",
   band(13800, TITLE_Y) == band(400, TITLE_Y) and band(13800, LEG_Y) == band(400, LEG_Y))
PAGE_Y = (0, 240)
pages = [band(ms, PAGE_Y) for ms in (14800, 15200, 15600)]
ok("a hold gives the page, and FX walks its four effects",
   len(set(pages)) == 3 and band(14800, PAGE_Y) != band(13800, PAGE_Y))
ok("..and the next hold opens where the last left off", band(16300, PAGE_Y) == band(15600, PAGE_Y))
ok("..and the knobs come back at the page's", band(16800, TITLE_Y) == band(13400, TITLE_Y)
   and band(16800, LEG_Y) == band(13400, LEG_Y))

sys.exit(1 if bad else 0)
