# -*- coding: utf-8 -*-
"""Render one 1080x1920 animated-typography Reel, in the house format.

A copy of Posts/make_reels.py (which stays the tool for hand-made batches),
adapted to run unattended on GitHub's Linux machines for the AI-written daily
study: fonts come from scripts/fonts (the site's own Lora and Source Sans 3,
since Georgia and Segoe UI exist only on Windows), ffmpeg is whatever is on
the PATH, the cache is a temporary folder, and scripts/ig_study_post.py calls
make_reel() for a single post instead of main() walking a batch.

Notes from the original follow.

Rebuilt from the finished Reels in Posts/Videos/, because no build script was
ever kept. Everything below was measured off a frame of Post66 rather than
guessed, so a new batch cuts together with the old ones:

    header y 126     symbol y 395-585     eyebrow y 646
    caption band y 840-1160, framed by four tick marks inset 70px
    stat watermark overlapping the caption; labelled figure y 1220-1347
    bottom rule y 1771, handle y 1840

Two details about the original that are easy to miss and matter a lot:

  * The captions appear word by word, timed to the voice. edge-tts returns
    SentenceBoundary events for these voices (not WordBoundary), so each
    script line is written as one sentence, the sentence's real spoken
    duration is read back from the synthesiser, and the words inside it are
    staggered across that measured window. Nothing here guesses at timing.

  * The numbers count up. A frame of Post66 shows "927" and "887" for a study
    of 931 adults -- not errors, just the animation caught mid-count. Both
    figures ease up to the true value and hold, the small one lagging.

Speech comes from Microsoft neural TTS via edge-tts (Andrew and Ava,
alternating). Music is a Creative Commons track per post, drawn from the pool
the previous batch already vetted (music_tracks.json) and credited in
Content/Post67-87 Media Credits.txt.

    python make_reels.py              # every post in reel_scripts.json
    python make_reels.py 67           # just one
    python make_reels.py 67 --plate   # write a still plate to _reeltest/
"""
import asyncio
import json
import math
import os
import random
import subprocess
import sys
import urllib.request

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import shutil
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TRACKS = os.path.join(HERE, "reel_music.json")
CACHE = os.path.join(tempfile.gettempdir(), "tcp-reel-cache")
TEST = CACHE

FFMPEG = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"

W, H, FPS = 1080, 1920, 25
FONTS = os.path.join(HERE, "fonts")
SERIF_B = os.path.join(FONTS, "Lora-Bold.ttf")
SERIF = os.path.join(FONTS, "Lora-Regular.ttf")
SANS_SB = os.path.join(FONTS, "SourceSans3-SemiBold.ttf")

CREAM = (245, 240, 230)

# Measured geometry.
HEADER_BASE = 126
SYM_TOP, SYM_SIZE = 398, 188
EYEBROW_TOP = 626
CAP_TOP, CAP_BOT = 840, 1160
CAP_MAX_W = 940
TICK_INSET, TICK_LEN, TICK_W = 70, 92, 3
STAT2_TOP = 1215
RULE2_Y, RULE2_W = 1305, 286
LABEL_TOP = 1328
RULE_Y, RULE_W = 1771, 290
HANDLE_TOP = 1806
CAP_SIZES = (86, 80, 74, 68, 62)

# The Reel backgrounds cycle through a set of hues rather than the three
# templates the old notes describe -- Post62-66 ran blue, green, plum, orange,
# slate. Each is (base, wash): the dark ground and the soft light bloom.
THEMES = {
    "blue":   ((30, 42, 62), (96, 128, 186)),
    "green":  ((28, 46, 32), (104, 152, 96)),
    "plum":   ((48, 28, 44), (166, 100, 138)),
    "orange": ((56, 34, 20), (206, 130, 66)),
    "slate":  ((34, 42, 48), (140, 158, 170)),
}


# ---------------------------------------------------------------- symbols

def sym_grid4(d, s, c):
    r = s * 0.40
    for i, (x, y) in enumerate([(0, 0), (1, 0), (0, 1), (1, 1)]):
        box = [x * r * 1.18, y * r * 1.18, x * r * 1.18 + r, y * r * 1.18 + r]
        d.rounded_rectangle(box, radius=r * 0.22, outline=c, width=7,
                            fill=c if i == 3 else None)


def sym_scales(d, s, c):
    d.line([s * .5, s * .14, s * .5, s * .80], fill=c, width=7)     # post
    d.line([s * .16, s * .30, s * .84, s * .30], fill=c, width=7)   # beam
    for x in (s * .16, s * .84):                                    # hanging pans
        d.line([x, s * .30, x, s * .42], fill=c, width=5)
        d.arc([x - s * .15, s * .28, x + s * .15, s * .58], 0, 180, fill=c, width=7)
    d.line([s * .28, s * .82, s * .72, s * .82], fill=c, width=7)   # base


def sym_donut(d, s, c):
    d.ellipse([s * .08, s * .08, s * .92, s * .92], outline=c, width=9)
    d.arc([s * .08, s * .08, s * .92, s * .92], -90, 13, fill=c, width=22)


def sym_phone(d, s, c):
    d.rounded_rectangle([s * .26, s * .04, s * .74, s * .96], radius=s * .1,
                        outline=c, width=7)
    d.line([s * .44, s * .14, s * .56, s * .14], fill=c, width=6)
    d.ellipse([s * .46, s * .80, s * .54, s * .88], outline=c, width=5)


def sym_heart(d, s, c):
    d.arc([s * .10, s * .16, s * .52, s * .58], 160, 350, fill=c, width=8)
    d.arc([s * .48, s * .16, s * .90, s * .58], 190, 20, fill=c, width=8)
    d.line([s * .13, s * .44, s * .5, s * .90], fill=c, width=8)
    d.line([s * .87, s * .44, s * .5, s * .90], fill=c, width=8)


def sym_monitor(d, s, c):
    d.rounded_rectangle([s * .06, s * .14, s * .94, s * .70], radius=s * .06,
                        outline=c, width=7)
    d.line([s * .5, s * .70, s * .5, s * .86], fill=c, width=7)
    d.line([s * .30, s * .88, s * .70, s * .88], fill=c, width=7)


def sym_shield(d, s, c):
    d.line([s * .5, s * .06, s * .08, s * .22], fill=c, width=7)
    d.line([s * .5, s * .06, s * .92, s * .22], fill=c, width=7)
    d.line([s * .08, s * .22, s * .08, s * .50], fill=c, width=7)
    d.line([s * .92, s * .22, s * .92, s * .50], fill=c, width=7)
    d.line([s * .08, s * .50, s * .5, s * .95], fill=c, width=7)
    d.line([s * .92, s * .50, s * .5, s * .95], fill=c, width=7)


def sym_book(d, s, c):
    d.line([s * .5, s * .22, s * .5, s * .90], fill=c, width=6)
    for sign, edge in ((-1, s * .04), (1, s * .96)):
        d.line([s * .5, s * .22, edge, s * .12], fill=c, width=7)   # top page edge
        d.line([edge, s * .12, edge, s * .78], fill=c, width=7)     # outer edge
        d.line([edge, s * .78, s * .5, s * .90], fill=c, width=7)   # bottom edge


def sym_pill(d, s, c):
    d.rounded_rectangle([s * .08, s * .34, s * .92, s * .66], radius=s * .16,
                        outline=c, width=8)
    d.line([s * .5, s * .34, s * .5, s * .66], fill=c, width=8)


def sym_bars(d, s, c):
    for i, hh in enumerate((.34, .58, .86, .46)):
        x = s * (.10 + i * .22)
        d.rectangle([x, s * (.94 - hh), x + s * .13, s * .94], outline=c, width=6)


def sym_wave(d, s, c):
    pts = []
    for i in range(61):
        f = i / 60
        x = s * (.04 + .92 * f)
        env = math.sin(math.pi * f) ** 0.7
        y = s * (.5 - .34 * env * math.sin(f * 11.0))
        pts.append((x, y))
    d.line(pts, fill=c, width=7, joint="curve")


def sym_brain(d, s, c):
    d.ellipse([s * .08, s * .12, s * .92, s * .88], outline=c, width=7)
    d.line([s * .5, s * .14, s * .5, s * .86], fill=c, width=6)
    for y in (.30, .50, .70):                                       # folds
        d.arc([s * .14, s * (y - .10), s * .50, s * (y + .10)],
              90, 270, fill=c, width=6)
        d.arc([s * .50, s * (y - .10), s * .86, s * (y + .10)],
              270, 90, fill=c, width=6)


def sym_network(d, s, c):
    pts = [(.5, .10), (.12, .42), (.88, .42), (.30, .88), (.70, .88)]
    for i in (1, 2, 3, 4):
        d.line([s * pts[0][0], s * pts[0][1], s * pts[i][0], s * pts[i][1]],
               fill=c, width=5)
    d.line([s * pts[3][0], s * pts[3][1], s * pts[4][0], s * pts[4][1]],
           fill=c, width=5)
    for i, (x, y) in enumerate(pts):
        r = s * (.11 if i == 0 else .075)
        d.ellipse([s * x - r, s * y - r, s * x + r, s * y + r],
                  outline=c, width=6, fill=c if i == 0 else None)


def sym_stack(d, s, c):
    for i in range(4):
        o = s * .055 * i
        d.rounded_rectangle([s * .12 + o, s * .10 + o * 1.5,
                             s * .74 + o, s * .40 + o * 1.5],
                            radius=s * .05, outline=c, width=6)


def sym_clipboard(d, s, c):
    d.rounded_rectangle([s * .16, s * .12, s * .84, s * .94], radius=s * .07,
                        outline=c, width=7)
    d.rounded_rectangle([s * .38, s * .04, s * .62, s * .20], radius=s * .05,
                        outline=c, width=6)
    for i in range(3):
        y = s * (.42 + i * .17)
        d.line([s * .30, y, s * .70, y], fill=c, width=6)


def sym_flame(d, s, c):
    d.arc([s * .18, s * .40, s * .82, s * .96], 0, 180, fill=c, width=8)
    d.line([s * .18, s * .68, s * .30, s * .30], fill=c, width=8)
    d.line([s * .30, s * .30, s * .44, s * .46], fill=c, width=8)
    d.line([s * .44, s * .46, s * .56, s * .04], fill=c, width=8)
    d.line([s * .56, s * .04, s * .74, s * .40], fill=c, width=8)
    d.line([s * .74, s * .40, s * .82, s * .68], fill=c, width=8)


def sym_headset(d, s, c):
    d.arc([s * .10, s * .12, s * .90, s * .78], 180, 360, fill=c, width=8)
    for x in (s * .10, s * .70):
        d.rounded_rectangle([x, s * .44, x + s * .20, s * .82], radius=s * .07,
                            outline=c, width=7)


def sym_map(d, s, c):
    d.line([s * .06, s * .26, s * .36, s * .10], fill=c, width=7)
    d.line([s * .36, s * .10, s * .66, s * .28], fill=c, width=7)
    d.line([s * .66, s * .28, s * .94, s * .12], fill=c, width=7)
    d.line([s * .06, s * .26, s * .06, s * .82], fill=c, width=7)
    d.line([s * .36, s * .10, s * .36, s * .66], fill=c, width=6)
    d.line([s * .66, s * .28, s * .66, s * .84], fill=c, width=6)
    d.line([s * .94, s * .12, s * .94, s * .68], fill=c, width=7)
    d.line([s * .06, s * .82, s * .36, s * .66], fill=c, width=7)
    d.line([s * .36, s * .66, s * .66, s * .84], fill=c, width=7)
    d.line([s * .66, s * .84, s * .94, s * .68], fill=c, width=7)


def sym_clock(d, s, c):
    d.ellipse([s * .06, s * .06, s * .94, s * .94], outline=c, width=8)
    d.line([s * .5, s * .5, s * .5, s * .22], fill=c, width=7)
    d.line([s * .5, s * .5, s * .70, s * .60], fill=c, width=7)


def sym_briefcase(d, s, c):
    d.rounded_rectangle([s * .06, s * .28, s * .94, s * .88], radius=s * .07,
                        outline=c, width=7)
    d.rounded_rectangle([s * .36, s * .10, s * .64, s * .30], radius=s * .05,
                        outline=c, width=6)
    d.line([s * .06, s * .54, s * .94, s * .54], fill=c, width=6)


def sym_podium(d, s, c):
    for i, (hh, lab) in enumerate(((.52, 2), (.86, 1), (.36, 3))):
        x = s * (.08 + i * .32)
        d.rectangle([x, s * (.94 - hh), x + s * .24, s * .94], outline=c, width=6)


SYMBOLS = {
    "grid4": sym_grid4, "scales": sym_scales, "donut": sym_donut,
    "phone": sym_phone, "heart": sym_heart, "monitor": sym_monitor,
    "shield": sym_shield, "book": sym_book, "pill": sym_pill,
    "bars": sym_bars, "wave": sym_wave, "brain": sym_brain,
    "network": sym_network, "stack": sym_stack, "clipboard": sym_clipboard,
    "flame": sym_flame, "headset": sym_headset, "map": sym_map,
    "clock": sym_clock, "briefcase": sym_briefcase, "podium": sym_podium,
}


class _Thick:
    """Lets the glyph code above be written in final stroke widths while the
    sprite is actually drawn at 3x for antialiasing -- without it, a width=7
    line comes out of the downsample at barely two pixels and the symbols
    render as faint scratches."""

    def __init__(self, draw, scale):
        self._d, self._k = draw, scale

    def __getattr__(self, name):
        fn = getattr(self._d, name)

        def call(*a, **kw):
            if "width" in kw:
                kw["width"] = max(1, round(kw["width"] * self._k))
            return fn(*a, **kw)
        return call


def symbol_sprite(name, size, alpha, rotate=0.0):
    """One symbol on a transparent square, drawn at 3x and downsampled so the
    strokes survive the rotation."""
    ss = size * 3
    im = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    SYMBOLS[name](_Thick(ImageDraw.Draw(im), 3), ss, CREAM + (255,))
    im = im.resize((size, size), Image.LANCZOS)
    if rotate:
        im = im.rotate(rotate, resample=Image.BICUBIC, expand=False)
    if alpha < 1:
        a = im.getchannel("A").point(lambda v: int(v * alpha))
        im.putalpha(a)
    return im


# ---------------------------------------------------------------- plate

def tracked(draw, xy, text, font, fill, track, centre=True):
    w = sum(draw.textlength(ch, font=font) for ch in text) + track * (len(text) - 1)
    x, y = xy
    if centre:
        x -= w / 2
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + track
    return w


def build_plate(theme, symbol, tag, seed):
    """Everything that never moves: ground, bloom, grain, header, symbol,
    eyebrow, the four tick marks, the bottom rule and the handle."""
    base, wash = THEMES[theme]
    rnd = random.Random(seed)

    # Ground and bloom, built small and scaled up -- a per-pixel loop at this
    # size is minutes of work for something that is blurred anyway.
    small = Image.new("RGB", (68, 120), base)
    d = ImageDraw.Draw(small)
    for i in range(3):
        cx = rnd.uniform(0.12, 0.72) * 68
        cy = rnd.uniform(0.18, 0.62) * 120
        rr = rnd.uniform(0.40, 0.72) * 120
        for step in range(14, 0, -1):
            t = step / 14
            col = tuple(round(base[k] + (wash[k] - base[k]) * (1 - t) * 0.55)
                        for k in range(3))
            r = rr * t
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    plate = small.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(40))

    # Vignette.
    vig = Image.new("L", (68, 120), 0)
    ImageDraw.Draw(vig).ellipse([-16, -28, 84, 148], fill=255)
    vig = vig.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(60))
    plate = Image.composite(plate, Image.new("RGB", (W, H), tuple(
        max(0, v - 16) for v in base)), vig)

    # Grain.
    noise = Image.effect_noise((W // 2, H // 2), 26).resize((W, H))
    plate = Image.blend(plate, Image.merge("RGB", (noise, noise, noise)), 0.045)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)

    # Big ghost of the symbol, low and off-centre, as in the original.
    ghost = symbol_sprite(symbol, 430, 0.032, rotate=rnd.uniform(-14, 14))
    layer.alpha_composite(ghost, (int(W * 0.14), 1230))

    f_head = ImageFont.truetype(SANS_SB, 31)
    bb = f_head.getbbox("THE CLINICAL PERSPECTIVE")
    tracked(ld, (W / 2, HEADER_BASE - bb[3]), "THE CLINICAL PERSPECTIVE",
            f_head, CREAM + (235,), 3.2)

    sprite = symbol_sprite(symbol, SYM_SIZE, 0.52, rotate=-8)
    layer.alpha_composite(sprite, ((W - SYM_SIZE) // 2, SYM_TOP))

    f_eye = ImageFont.truetype(SANS_SB, 26)
    tracked(ld, (W / 2, EYEBROW_TOP), tag.upper(), f_eye, CREAM + (108,), 9)

    for x in (TICK_INSET, W - TICK_INSET - TICK_W):
        for y in (CAP_TOP, CAP_BOT - TICK_LEN):
            ld.rectangle([x, y, x + TICK_W, y + TICK_LEN], fill=CREAM + (120,))

    ld.rectangle([(W - RULE_W) // 2, RULE_Y, (W + RULE_W) // 2, RULE_Y + 2],
                 fill=CREAM + (90,))
    ld.ellipse([W // 2 - 5, RULE_Y - 3, W // 2 + 5, RULE_Y + 7], fill=CREAM + (215,))

    f_handle = ImageFont.truetype(SANS_SB, 34)
    hb = f_handle.getbbox("@the_clinical_perspective")
    ld.text(((W - (hb[2] - hb[0])) // 2 - hb[0], HANDLE_TOP - hb[1]),
            "@the_clinical_perspective", font=f_handle, fill=CREAM + (225,))

    plate = plate.convert("RGBA")
    plate.alpha_composite(layer)
    return plate.convert("RGB")


# ---------------------------------------------------------------- captions

def layout_caption(text):
    """Largest size at which the sentence fits the caption band in <=3 lines."""
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    for size in CAP_SIZES:
        font = ImageFont.truetype(SERIF_B, size)
        lines, cur = [], []
        for word in text.split():
            trial = cur + [word]
            if cur and probe.textlength(" ".join(trial), font=font) > CAP_MAX_W:
                lines.append(cur)
                cur = [word]
            else:
                cur = trial
        if cur:
            lines.append(cur)
        if len(lines) <= 3:
            return font, lines, size
    return font, lines, size


# ---------------------------------------------------------------- audio

def voice_name(v):
    return {"Andrew": "en-US-AndrewNeural", "Ava": "en-US-AvaNeural"}[v]


def synth(post):
    """Speak the script and read back where each sentence actually lands."""
    import edge_tts
    import hashlib
    # Keyed on the words and voice, not just the post number, so an edited
    # script can never be timed against stale narration.
    key = hashlib.sha1((post["voice"] + "|".join(post["blocks"])).encode()).hexdigest()[:12]
    out = os.path.join(CACHE, f"voice-{post['post']}-{key}.mp3")
    meta = os.path.join(CACHE, f"voice-{post['post']}-{key}.json")
    if os.path.exists(out) and os.path.exists(meta):
        return out, json.load(open(meta, encoding="utf-8"))

    text = " ".join(post["blocks"])
    rate = "-3%" if post["voice"] == "Andrew" else "+0%"

    async def run():
        c = edge_tts.Communicate(text, voice_name(post["voice"]), rate=rate)
        sents = []
        with open(out, "wb") as f:
            async for ch in c.stream():
                if ch["type"] == "audio":
                    f.write(ch["data"])
                elif ch["type"] == "SentenceBoundary":
                    sents.append({"text": ch["text"],
                                  "start": ch["offset"] / 1e7,
                                  "dur": ch["duration"] / 1e7})
        return sents

    # The free voice service drops a request now and then (it did one try in
    # four while this was being built), so try a few times before giving up.
    import time
    for attempt in range(6):
        try:
            raw = asyncio.run(run())
            if raw:
                break
        except Exception as err:  # noqa: BLE001 - every failure here is "try again"
            print(f"      voice attempt {attempt + 1} failed: {type(err).__name__}")
        time.sleep(5 * (attempt + 1))
    else:
        raise SystemExit("the voice service would not speak the script after six tries")
    sents = align(raw, post["blocks"])
    json.dump(sents, open(meta, "w", encoding="utf-8"), indent=1)
    return out, sents


def align(sents, blocks):
    """Fold the synthesiser's sentences back onto the script's caption blocks.

    A block like "Both worked. Both worked well." is two sentences to the
    synthesiser but one caption on screen, so the timings have to be merged
    rather than matched one to one -- otherwise every caption after the first
    such block is shown against the wrong audio.
    """
    def norm(s):
        return "".join(ch for ch in s.lower() if ch.isalnum())

    out, i = [], 0
    for b in blocks:
        want, got, first = norm(b), "", i
        while i < len(sents) and len(got) < len(want):
            got += norm(sents[i]["text"])
            i += 1
        if got != want or first >= len(sents):
            break
        last = sents[i - 1]
        out.append({"text": b, "start": sents[first]["start"],
                    "dur": last["start"] + last["dur"] - sents[first]["start"]})
    if len(out) == len(blocks):
        return out

    # Could not line them up; share the measured speech evenly rather than
    # caption the wrong words.
    total = sents[-1]["start"] + sents[-1]["dur"] if sents else 30.0
    n = len(blocks)
    print("      note: could not align sentences, timing shared evenly")
    return [{"text": b, "start": total * k / n, "dur": total / n}
            for k, b in enumerate(blocks)]


def music_for(post, tracks):
    t = tracks[post["post"] % len(tracks)]
    # Not every track URL ends in a filename -- the Jamendo ones are all query
    # string ("?trackid=...&format=mp32"), which is not a legal Windows path.
    # Name the cache file after a digest of the URL instead of its tail.
    import hashlib
    tag = hashlib.sha1(t["url"].encode()).hexdigest()[:12]
    path = os.path.join(CACHE, f"music-{tag}.mp3")
    if not os.path.exists(path):
        req = urllib.request.Request(t["url"], headers={"User-Agent": "TCP/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r, open(path, "wb") as f:
            f.write(r.read())
    return path, t


# ---------------------------------------------------------------- render

def ease(x):
    return 1 - (1 - x) ** 3


def render(post, tracks, plate_only=False):
    voice_mp3, sents = synth(post)
    lead, tail = 0.9, 1.7
    speech_end = sents[-1]["start"] + sents[-1]["dur"]
    total = lead + speech_end + tail
    frames = int(total * FPS)

    plate = build_plate(post["theme"], post["symbol"], post["tag"],
                        seed=post["post"])
    if plate_only:
        os.makedirs(TEST, exist_ok=True)
        p = os.path.join(TEST, f"plate-{post['post']}.png")
        plate.save(p)
        print(f"  wrote {os.path.relpath(p, HERE)}")
        return

    blocks = []
    for i, s in enumerate(sents):
        font, lines, size = layout_caption(post["blocks"][i])
        blocks.append({"font": font, "lines": lines, "size": size,
                       "start": lead + s["start"], "dur": s["dur"]})

    stat = post.get("stat")
    f_stat_big = ImageFont.truetype(SERIF, 150)
    f_stat_small = ImageFont.truetype(SERIF, 74)
    f_label = ImageFont.truetype(SANS_SB, 26)

    # Drifting ghost copies of the symbol, as in the original.
    rnd = random.Random(post["post"] * 977)
    motes = []
    for _ in range(7):
        size = rnd.randint(54, 96)
        motes.append({"sprite": symbol_sprite(post["symbol"], size, 0.070,
                                              rotate=rnd.uniform(-30, 30)),
                      "x": rnd.uniform(0.04, 0.92) * W,
                      "y": rnd.uniform(0.06, 0.94) * H,
                      "dx": rnd.uniform(-5, 5), "dy": rnd.uniform(-9, -3)})

    out_mp4 = os.path.join(CACHE, f"video-{post['post']}.mp4")
    cmd = [FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "23",
           "-pix_fmt", "yuv420p", out_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    for fi in range(frames):
        t = fi / FPS
        frame = plate.copy()

        mote_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for m in motes:
            x = int(m["x"] + m["dx"] * t) % (W + 200) - 100
            y = int(m["y"] + m["dy"] * t) % (H + 200) - 100
            mote_layer.alpha_composite(m["sprite"], (x, y))
        frame = Image.alpha_composite(frame.convert("RGBA"), mote_layer).convert("RGB")

        active = None
        for b in blocks:
            if b["start"] <= t < b["start"] + b["dur"]:
                active = b
        # The closing line stays up through the tail rather than leaving the
        # last second and a half blank.
        if active is None and t >= blocks[-1]["start"]:
            active = blocks[-1]
        is_last = active is blocks[-1]

        band = (0, CAP_TOP - 60, W, CAP_BOT + 300)
        overlay = Image.new("RGBA", (W, band[3] - band[1]), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)

        if active:
            rel = t - active["start"]
            fade_out = 1.0 if is_last else max(
                0.0, min(1.0, (active["dur"] - rel) / 0.28))
            words = [w for line in active["lines"] for w in line]
            n = max(1, len(words))
            spread = active["dur"] * 0.55
            lh = int(active["size"] * 1.28)
            block_h = lh * len(active["lines"])
            y = (CAP_TOP + CAP_BOT) // 2 - block_h // 2 - band[1]
            wi = 0

            # The stat watermark sits behind the words.
            if stat and stat.get("block") == blocks.index(active):
                up = max(0.0, min(1.0, (rel - 0.15) / 1.25))
                shown = fmt_stat(stat, ease(up))
                a = int(48 * min(1.0, rel / 0.35) * fade_out)
                bb = f_stat_big.getbbox(shown)
                od.text((W - 74 - (bb[2] - bb[0]),
                         y + block_h - lh * 0.80), shown,
                        font=f_stat_big, fill=CREAM + (a,))

            for line in active["lines"]:
                lw = probe.textlength(" ".join(line), font=active["font"])
                x = (W - lw) / 2
                for word in line:
                    appear = rel - spread * (wi / n)
                    wa = max(0.0, min(1.0, appear / 0.22)) * fade_out
                    if wa > 0.01:
                        od.text((x, y), word, font=active["font"],
                                fill=CREAM + (int(255 * wa),))
                    x += probe.textlength(word + " ", font=active["font"])
                    wi += 1
                y += lh

            if stat and stat.get("block") == blocks.index(active):
                up2 = max(0.0, min(1.0, (rel - 0.37) / 1.25))
                shown = fmt_stat(stat, ease(up2))
                a = int(255 * min(1.0, max(0.0, (rel - 0.30) / 0.4)) * fade_out)
                bb = f_stat_small.getbbox(shown)
                od.text(((W - (bb[2] - bb[0])) / 2 - bb[0],
                         STAT2_TOP - band[1]), shown,
                        font=f_stat_small, fill=CREAM + (int(a * 0.42),))
                od.rectangle([(W - RULE2_W) // 2, RULE2_Y - band[1],
                              (W + RULE2_W) // 2, RULE2_Y - band[1] + 2],
                             fill=CREAM + (int(a * 0.40),))
                tracked(od, (W / 2, LABEL_TOP - band[1]), stat["label"],
                        f_label, CREAM + (int(a * 0.62),), 4)

        frame.paste(Image.alpha_composite(
            frame.crop(band).convert("RGBA"), overlay).convert("RGB"), band[:2])
        # The cover as a title card: held, then faded into the Reel, all
        # inside the silent lead-in. Instagram takes the first frame as the
        # grid thumbnail when no cover can be uploaded (Buffer's free plan),
        # so this is what makes the grid match the hand-made Reels.
        intro = post.get("intro")
        if intro is not None and t < INTRO_HOLD + INTRO_FADE:
            k = 1.0 if t < INTRO_HOLD else 1.0 - (t - INTRO_HOLD) / INTRO_FADE
            frame = Image.blend(frame, intro, max(0.0, min(1.0, k)))
        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit(f"ffmpeg failed on post {post['post']}")

    # Three inputs: the silent picture, the voice, and the looped music bed.
    # The voice is delayed by the lead-in so the first caption is already on
    # screen when it starts speaking.
    music, track = music_for(post, tracks)
    fade_at = max(0.0, total - 2.2)
    mix = (f"[1:a]adelay={int(lead * 1000)}:all=1[v];"
           f"[2:a]volume=0.085,afade=t=in:d=2.0,"
           f"afade=t=out:st={fade_at:.2f}:d=2.0[m];"
           f"[v][m]amix=inputs=2:duration=longest:dropout_transition=0,"
           f"aresample=24000[a]")
    dest = post["dest"]
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", out_mp4,
                    "-i", voice_mp3,
                    "-stream_loop", "-1", "-i", music,
                    "-filter_complex", mix, "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "96k", "-ac", "1",
                    "-t", f"{total:.2f}", "-movflags", "+faststart", dest],
                   check=True)
    print(f"  Post{post['post']}  {total:5.1f}s  {post['voice']:<7} "
          f"{post['theme']:<7} {os.path.basename(dest)}")
    return {"post": post["post"], "track": track, "seconds": round(total, 1)}


def fmt_stat(stat, progress):
    v = stat["value"] * progress
    if isinstance(stat["value"], float):
        s = f"{v:.1f}"
    else:
        s = f"{int(round(v)):,}"
    return s + stat.get("suffix", "")


THEME_ORDER = ["blue", "green", "plum", "orange", "slate"]

# Title card timing, inside the 0.9 s of silence before the first line.
INTRO_HOLD, INTRO_FADE = 0.5, 0.35


def intro_frame(cover):
    """A 1080x1350 cover set on a 1080x1920 frame: the cover centred, the
    space above and below filled by stretching the cover's own top and bottom
    rows, so its gradient runs on with no seam. Instagram's grid shows the
    middle of the frame, which is the cover."""
    cover = cover.convert("RGB")
    ch = round(cover.height * W / cover.width)
    cover = cover.resize((W, ch), Image.LANCZOS)
    top = (H - ch) // 2
    bg = Image.new("RGB", (W, H))
    bg.paste(cover.crop((0, 0, W, 1)).resize((W, top)), (0, 0))
    bg.paste(cover.crop((0, ch - 1, W, ch)).resize((W, H - top - ch)), (0, top + ch))
    bg.paste(cover, (0, top))
    return bg


def make_reel(post, dest):
    """Render one Reel to dest (an .mp4 path).

    post needs: post (a number; it seeds the background, motes and music),
    tag, voice ("Andrew" or "Ava"), theme, symbol, blocks, and optionally
    stat {value, suffix, label, block}. Returns the music track used, for
    the credit line the caption must carry, and the length in seconds.
    """
    os.makedirs(CACHE, exist_ok=True)
    if post["symbol"] not in SYMBOLS:
        post = dict(post, symbol="book")
    tracks = json.load(open(TRACKS, encoding="utf-8"))
    post = dict(post, dest=dest)
    return render(post, tracks)


if __name__ == "__main__":
    # python scripts/reel_maker.py spec.json out.mp4  -- for trying one by hand
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    print(make_reel(spec, sys.argv[2]))
