# -*- coding: utf-8 -*-
"""Make and post the Instagram Reel for the day's AI-written study.

Two steps, run at different times on purpose:

    python scripts/ig_study_post.py make              # in the daily build, ~midnight
    python scripts/ig_study_post.py publish [--live]  # in post-study.yml, after the build

`make` draws the Reel's 1080x1350 cover for the study dated today, if
scripts/auto_study.py wrote it, and saves it to assets/ig/. The build commits
it and the site serves it: Instagram takes the cover only as a public URL.

`publish` renders the Reel with scripts/reel_maker.py (the house format:
narrated lines appearing word by word, a figure counting up, a CC music bed),
uploads the video file straight to Instagram with that cover, then posts the
same Reel to the Facebook Page. The video is uploaded from the runner, so it
never has to be hosted anywhere. Without --live it checks the Meta connection
and renders nothing. It refuses to post twice: it reads the account's recent
posts first and stops if one already links to the study.

If the Meta token is missing or rejected (Meta blocked the developer account
twice in October 2026), or the Reel cannot be made, it says why, opens one
GitHub issue (GitHub emails the owner), and exits cleanly so the morning does
not go red every day. The study itself is already on the site by then.
"""
import argparse
import colorsys
import datetime
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
SOURCE = os.path.join(HERE, "studies-source.json")
OUT_DIR = os.path.join(SITE, "assets", "ig")
LOGO = os.path.join(SITE, "assets", "logo.png")
BASE_URL = "https://theclinicalperspective.org"
API = os.environ.get("IG_API_BASE", "https://graph.facebook.com/v23.0")
HANDLE = "@the_clinical_perspective"
# Every study whose Reel has gone out. The post workflow commits it, so a study
# is never posted twice: on 2026-12-29 the morning run re-posted study 130,
# because a build run by hand after 7pm Eastern had dated it that UTC day and
# the writer then (rightly) wrote nothing new in the morning.
POSTED = os.path.join(HERE, "ai-reels-posted.json")


def posted_before(entry):
    try:
        done = json.load(io.open(POSTED, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return next((p for p in done if p.get("index") == entry["index"]), None)


def mark_posted(entry, where):
    try:
        done = json.load(io.open(POSTED, encoding="utf-8"))
    except (OSError, ValueError):
        done = []
    done.append({"index": entry["index"], "title": entry["title"], "where": where,
                 "when": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")})
    with io.open(POSTED, "w", encoding="utf-8", newline="\n") as f:
        json.dump(done, f, indent=1, ensure_ascii=False)
        f.write("\n")

sys.path.insert(0, HERE)


# ------------------------------------------------------------------ which study

def eastern_today():
    """The date the writer and build.py use: date.today() on the machine that
    runs them (UTC on GitHub). It must match, or a build that runs after 7pm
    Eastern dates the study tomorrow and this looks for one dated today."""
    return datetime.date.today()


def todays_study(day):
    with io.open(SOURCE, encoding="utf-8") as f:
        entries = json.load(f)
    for e in entries:
        if e.get("date") == day and e.get("writtenBy") and e.get("card") \
                and e.get("reel") and not e.get("draft"):
            return e
    return None


def slug_for(entry):
    """The page name build.py gave this study, read from what it published,
    so the caption links to the page that actually exists."""
    with io.open(os.path.join(SITE, "data", "studies.json"), encoding="utf-8") as f:
        for s in json.load(f):
            if s.get("index") == entry["index"]:
                return s["slug"]
    raise SystemExit(f"study {entry['index']} is not in data/studies.json; "
                     f"has the daily build run?")


def card_path(entry):
    return os.path.join(OUT_DIR, f"study-{entry['index']}-cover.jpg")


def card_url(entry):
    return f"{BASE_URL}/assets/ig/study-{entry['index']}-cover.jpg"


# ------------------------------------------------------------------ the card

W, H = 1080, 1350
CREAM = (251, 243, 234)
INK = (43, 33, 24)
TILE = (242, 233, 216)
LOGO_TOP, LOGO_SIZE = 84, 110
BRAND_BASE = 241
# Measured off the hand-made Reel covers (Posts/make_covers.py), so these sit
# in the profile grid without a seam.
EYEBROW_TOP = 477
HEAD_TOP = 529
HEAD_MAX_W = 860
HEAD_LEADING = 78
HEAD_SIZES = (62, 58, 54, 50, 46, 42)
RULE_Y, RULE_W, RULE_H = 1172, 74, 3
HANDLE_TOP = 1205
NOTE_TOP = 1262
BORDER_INSET = 34

# Covers alternate cream (odd study numbers) and colour (even), as the
# hand-made ones do, in the hue of the Reel's own colour theme.
THEME_BASE = {"blue": (34, 66, 120), "green": (46, 104, 70), "plum": (92, 44, 92),
              "orange": (148, 74, 40), "slate": (58, 70, 82)}
THEME_ACCENT = {"blue": (66, 70, 146), "green": (36, 104, 98), "plum": (132, 48, 66),
                "orange": (168, 86, 36), "slate": (70, 84, 100)}

# Fonts: the site's own (Lora, Source Sans 3) if their files are in
# scripts/fonts/, else what the Reel covers used on Windows, else the DejaVu
# fonts every Ubuntu machine has.
FONT_DIR = os.path.join(HERE, "fonts")
CANDIDATES = {
    "serif_b": ["Lora-Bold.ttf", "C:/Windows/Fonts/georgiab.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
    "serif_bi": ["Lora-BoldItalic.ttf", "C:/Windows/Fonts/georgiaz.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf"],
    "sans_sb": ["SourceSans3-SemiBold.ttf", "C:/Windows/Fonts/seguisb.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "sans": ["SourceSans3-Regular.ttf", "C:/Windows/Fonts/segoeui.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
}


def font(kind, size):
    from PIL import ImageFont
    for c in CANDIDATES[kind]:
        path = c if os.path.isabs(c) or ":" in c else os.path.join(FONT_DIR, c)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    raise SystemExit(f"no font found for {kind}; install fonts-dejavu-core")


def gradient(a, b):
    from PIL import Image
    # Built from two 1-pixel-wide ramps and resized: the per-pixel loop in
    # make_covers.py takes several seconds, this takes milliseconds and
    # looks the same.
    small = Image.new("RGB", (64, 80))
    px = small.load()
    for y in range(80):
        for x in range(64):
            t = (x / 63 + y / 79) / 2
            px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return small.resize((W, H), Image.BICUBIC)


def lighten(c, amt):
    return tuple(min(255, round(v + (255 - v) * amt)) for v in c)


def tint(c, light=0.86, sat=0.95):
    h, l, s = colorsys.rgb_to_hls(*[v / 255 for v in c])
    r, g, b = colorsys.hls_to_rgb(h, light, max(s, sat))
    return (round(r * 255), round(g * 255), round(b * 255))


def text_w(draw, s, f, track=0):
    return round(draw.textlength(s, font=f) + track * max(0, len(s) - 1)) if s else 0


def draw_tracked(draw, xy, s, f, fill, track):
    x, y = xy
    for ch in s:
        draw.text((x, y), ch, font=f, fill=fill)
        x += draw.textlength(ch, font=f) + track


def wrap(draw, words, fonts, max_w):
    """Words are (text, style) pairs. Greedy, but the two halves of the
    headline break at their boundary when the whole will not fit on a line,
    as on the Reel covers."""
    def width(line):
        return sum(draw.textlength(t, font=fonts[s]) for t, s in line) + \
            draw.textlength(" ", font=fonts[line[0][1]]) * (len(line) - 1)
    if width(words) <= max_w:
        return [words]
    lines = []
    for style in dict.fromkeys(s for _, s in words):
        cur = []
        for w in [x for x in words if x[1] == style]:
            if cur and width(cur + [w]) > max_w:
                lines.append(cur)
                cur = [w]
            else:
                cur.append(w)
        if cur:
            lines.append(cur)
    return lines


def render(entry):
    from PIL import Image, ImageDraw
    i = entry["index"]
    theme = (entry.get("reel") or {}).get("theme", "blue")
    if i % 2 == 0:                                  # colour card
        base = THEME_BASE[theme]
        card = gradient(base, lighten(base, 0.22))
        fill, accent, border, rule = CREAM, tint(base), lighten(base, 0.30), CREAM
        soft = lighten(base, 0.62)
    else:                                           # cream card
        card = gradient((255, 255, 255), (246, 238, 223))
        accent = THEME_ACCENT[theme]
        fill, border, rule = INK, (218, 213, 207), accent
        soft = (110, 98, 86)
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([BORDER_INSET, BORDER_INSET, W - BORDER_INSET - 1,
                         H - BORDER_INSET - 1], radius=10, outline=border, width=1)

    tile = Image.new("RGBA", (LOGO_SIZE, LOGO_SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle([0, 0, LOGO_SIZE - 1, LOGO_SIZE - 1],
                                           radius=22, fill=TILE + (255,))
    crest = Image.open(LOGO).convert("RGBA").resize((72, 72), Image.LANCZOS)
    tile.alpha_composite(crest, (19, 19))
    card.paste(tile, ((W - LOGO_SIZE) // 2, LOGO_TOP), tile)

    f_brand = font("serif_bi", 28)
    brand = "The Clinical Perspective"
    bb = f_brand.getbbox(brand)
    d.text(((W - (bb[2] - bb[0])) // 2 - bb[0], BRAND_BASE - bb[3]),
           brand, font=f_brand, fill=fill)

    f_eye = font("sans_sb", 24)
    eye = entry["tag"].upper()
    draw_tracked(d, ((W - text_w(d, eye, f_eye, 5)) // 2, EYEBROW_TOP), eye, f_eye, accent, 5)

    words = [(w, "plain") for w in entry["card"]["head"].split()] + \
            [(w, "accent") for w in entry["card"]["accent"].split()]
    for size in HEAD_SIZES:
        fonts = {"plain": font("serif_b", size), "accent": font("serif_bi", size)}
        lines = wrap(d, words, fonts, HEAD_MAX_W)
        if len(lines) <= 2:
            break
    leading = HEAD_LEADING if size >= 54 else round(size * 1.3)
    y = HEAD_TOP
    for line in lines:
        widths = [d.textlength(t, font=fonts[s]) for t, s in line]
        space = d.textlength(" ", font=fonts[line[0][1]])
        x = (W - (sum(widths) + space * (len(line) - 1))) / 2
        for (t, s), w in zip(line, widths):
            d.text((x, y), t, font=fonts[s], fill=accent if s == "accent" else fill)
            x += w + space
        y += leading

    d.rectangle([(W - RULE_W) // 2, RULE_Y, (W + RULE_W) // 2, RULE_Y + RULE_H - 1], fill=rule)
    f_handle = font("sans_sb", 30)
    hb = f_handle.getbbox(HANDLE)
    d.text(((W - (hb[2] - hb[0])) // 2 - hb[0], HANDLE_TOP - hb[1]), HANDLE,
           font=f_handle, fill=fill)
    f_note = font("sans", 22)
    note = "Written by AI and checked against the paper \u00b7 details in caption"
    nw = d.textlength(note, font=f_note)
    d.text(((W - nw) / 2, NOTE_TOP), note, font=f_note, fill=soft)
    return card


def make(day):
    entry = todays_study(day)
    if not entry:
        print(f"No AI-written study dated {day}, so no Reel cover to make.")
        return 0
    os.makedirs(OUT_DIR, exist_ok=True)
    path = card_path(entry)
    render(entry).save(path, "JPEG", quality=86, optimize=True, progressive=True)
    print(f"Reel cover for study {entry['index']}: {os.path.relpath(path, SITE)} "
          f"({os.path.getsize(path) // 1024} KB)")
    return 0


# ------------------------------------------------------------------ the caption

def caption(entry, track=None):
    url = f"{BASE_URL}/studies/{slug_for(entry)}.html"
    cite = " \u00b7 ".join(x for x in (entry.get("journal"), entry.get("authors"),
                                        entry.get("pubdate")) if x)
    tags = " ".join("#" + h for h in entry.get("hashtags", []) if h)
    music = (f"Music: {track['name']} by {track['author']} ({track['licence']})"
             if track else "")
    parts = [
        entry["title"],
        entry["blurb"],
        f"The full summary, with what the study can and cannot show and a link "
        f"to the paper: {url} (link in bio)",
        cite,
        "This summary was written by AI (Claude) and checked automatically "
        "against the paper. No person reviewed it before it was posted. "
        "Spotted an error? Email theclinicalperspective@gmail.com and we will "
        "correct it publicly.",
        music,
        tags,
    ]
    return "\n\n".join(p for p in parts if p)[:2200]   # Instagram's hard limit


# ------------------------------------------------------------------ the Reel

def make_video(entry, dest):
    """Render the Reel. Returns the music track, which the caption credits."""
    import reel_maker
    r = entry["reel"]
    spec = {"post": entry["index"], "tag": entry["tag"], "voice": r["voice"],
            "theme": r["theme"], "symbol": r["symbol"], "blocks": r["blocks"],
            "stat": r.get("stat"),
            # The designed cover opens the Reel, so it is also the thumbnail.
            "intro": reel_maker.intro_frame(render(entry))}
    return reel_maker.make_reel(spec, dest)["track"]


# ------------------------------------------------------------------ Meta

class MetaError(Exception):
    pass


def api(path, params=None, post=False, token=None):
    params = dict(params or {})
    params["access_token"] = token
    url = f"{API}/{path}"
    if post:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode(),
                                     method="POST")
    else:
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise MetaError(f"Meta API error {e.code} on {path.split('?')[0]}: "
                        f"{e.read().decode(errors='replace')[:500]}")


def upload_bytes(url, auth, path):
    """Send a local video to Meta's upload host. Both Instagram's resumable
    upload and the Facebook Reel upload take the file this way, with the
    token in a header and the size up front, so the video never needs a
    public URL."""
    data = open(path, "rb").read()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Authorization", f"OAuth {auth}")
    req.add_header("offset", "0")
    req.add_header("file_size", str(len(data)))
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            body = json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise MetaError(f"upload failed {e.code}: {e.read().decode(errors='replace')[:500]}")
    if body.get("success") is False:
        raise MetaError(f"upload reported failure: {body}")
    return body


def token_problem(token):
    if not token:
        return "IG_ACCESS_TOKEN is not set"
    try:
        info = api("debug_token", {"input_token": token}, token=token).get("data", {})
    except MetaError as e:
        return str(e)
    if not info.get("is_valid"):
        return f"the token is not valid: {info.get('error', {}).get('message', 'no reason given')}"
    return None


def already_posted(ig_user, token, url):
    recent = api(f"{ig_user}/media", {"fields": "caption,timestamp", "limit": 12},
                 token=token).get("data", [])
    return any(url in (m.get("caption") or "") for m in recent)


def wait_for(url, minutes=10):
    for _ in range(minutes * 6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"),
                                        timeout=20) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(10)
    return False


def post_instagram(ig_user, token, video, cover_url, text):
    made = api(f"{ig_user}/media", {"media_type": "REELS", "upload_type": "resumable",
                                     "caption": text, "cover_url": cover_url,
                                     "share_to_feed": "true"}, post=True, token=token)
    cid = made["id"]
    upload_bytes(made.get("uri") or f"https://rupload.facebook.com/ig-api-upload/"
                 f"{API.rsplit('/', 1)[-1]}/{cid}", token, video)
    for _ in range(60):                      # five minutes
        status = api(cid, {"fields": "status_code,status"}, token=token)
        if status.get("status_code") == "FINISHED":
            break
        if status.get("status_code") == "ERROR":
            raise MetaError(f"Instagram could not process the Reel: {status.get('status')}")
        time.sleep(5)
    else:
        raise MetaError("Instagram never finished processing the Reel")
    return api(f"{ig_user}/media_publish", {"creation_id": cid}, post=True,
               token=token).get("id")


def post_facebook(token, video, text):
    pages = api("me/accounts", {"fields": "id,name,access_token"}, token=token).get("data") or []
    if not pages:
        raise MetaError("no Facebook Page is reachable with this token")
    page = pages[0]
    ptoken = page.get("access_token") or token
    vid = api(f"{page['id']}/video_reels", {"upload_phase": "start"},
              post=True, token=ptoken).get("video_id")
    if not vid:
        raise MetaError("Facebook gave no video id")
    upload_bytes(f"https://rupload.facebook.com/video-upload/{API.rsplit('/', 1)[-1]}/{vid}",
                 ptoken, video)
    api(f"{page['id']}/video_reels", {"upload_phase": "finish", "video_id": vid,
                                      "video_state": "PUBLISHED", "description": text},
        post=True, token=ptoken)
    return vid


def file_issue_once(title, body):
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (token and repo):
        print("  (no GITHUB_TOKEN here, so no issue filed)")
        return
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "User-Agent": "the-clinical-perspective/1.0"}
    q = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/issues?labels=instagram&state=open",
        headers=headers)
    try:
        with urllib.request.urlopen(q, timeout=30) as r:
            if json.loads(r.read()):
                print("  an open 'instagram' issue already exists; not filing another")
                return
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/issues", method="POST", headers=headers,
            data=json.dumps({"title": title, "body": body, "labels": ["instagram"]}).encode())
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"  issue filed: {json.loads(r.read()).get('html_url')}")
    except urllib.error.HTTPError as err:
        print(f"  could not file the issue: {err.code}")


# ------------------------------------------------------------------ Buffer
#
# Meta blocked this account's developer app (October 2026, and still on
# 2026-12-28: "API access blocked."). Buffer publishes through its own approved
# Meta app instead, so when BUFFER_API_KEY is set the Reel goes through Buffer.
# Free plan: 3 channels, 10 scheduled posts each, API included. Docs:
# https://developers.buffer.com (GraphQL at api.buffer.com, uploads by tus).

BUFFER_API = "https://api.buffer.com"
BUFFER_UPLOADS = "https://uploads.buffer.com/uploads"


class BufferError(Exception):
    pass


def gql(key, query, variables=None):
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(BUFFER_API, data=body, method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "User-Agent": "the-clinical-perspective/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise BufferError(f"Buffer API error {e.code}: {e.read().decode(errors='replace')[:400]}")
    if out.get("errors"):
        raise BufferError("Buffer: " + "; ".join(x.get("message", "?") for x in out["errors"]))
    return out["data"]


def buffer_channels(key):
    """The organisation id and the Instagram and Facebook channels, looked up
    each run rather than stored, so reconnecting a channel needs no change here."""
    orgs = gql(key, "{ account { organizations { id name } } }")["account"]["organizations"]
    if not orgs:
        raise BufferError("the Buffer account has no organisation")
    org = orgs[0]["id"]
    chans = gql(key, "query($o: OrganizationId!) { channels(input: {organizationId: $o}) "
                     "{ id name service } }", {"o": org})["channels"]
    pick = {}
    for c in chans:
        svc = str(c.get("service", "")).lower()
        if svc in ("instagram", "facebook") and svc not in pick:
            pick[svc] = c
    return org, pick


def buffer_problem(key):
    """(problem or None, organisation id, {service: channel})."""
    try:
        org, pick = buffer_channels(key)
    except BufferError as e:
        return str(e), None, {}
    if "instagram" not in pick:
        return "no Instagram channel is connected in Buffer", org, pick
    return None, org, pick


def buffer_upload(key, org, path):
    """Upload the video with the tus protocol in a single request (a Reel is a
    few MB; the limit per request is 100 MB) and return Buffer's asset id."""
    import base64
    data = open(path, "rb").read()
    meta = ",".join(f"{k} {base64.b64encode(v.encode()).decode()}"
                    for k, v in (("filename", os.path.basename(path)), ("organizationId", org)))
    req = urllib.request.Request(BUFFER_UPLOADS, data=data, method="POST", headers={
        "Authorization": f"Bearer {key}", "Tus-Resumable": "1.0.0",
        "Content-Type": "application/offset+octet-stream",
        "Upload-Length": str(len(data)), "Upload-Metadata": meta,
        "User-Agent": "the-clinical-perspective/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            raw = r.read().decode(errors="replace")
            location = r.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        raise BufferError(f"Buffer upload failed {e.code}: {e.read().decode(errors='replace')[:400]}")
    try:
        body = json.loads(raw) if raw.strip() else {}
    except ValueError:
        body = {}
    asset = body.get("id") or (body.get("asset") or {}).get("id") or location.rstrip("/").rsplit("/", 1)[-1]
    if not asset:
        raise BufferError(f"Buffer upload gave no asset id: {raw[:300]}")
    return asset


CREATE_POST = """mutation($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}"""


def buffer_post(key, channel, service, asset, text, thumb_ms):
    """Schedule the Reel a few minutes ahead. Returns Buffer's post id."""
    due = (datetime.datetime.now(datetime.timezone.utc)
           + datetime.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    meta = ({"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}}
            if service == "instagram" else {"facebook": {"type": "reel"}})
    video = {"id": asset}
    if thumb_ms is not None:
        video["metadata"] = {"thumbnailOffset": thumb_ms}
    inp = {"channelId": channel, "text": text, "schedulingType": "automatic",
           "mode": "customScheduled", "dueAt": due, "needsApproval": False,
           "assets": [{"video": video}], "metadata": meta}
    last = None
    # The asset may still be processing just after the upload, and a chosen
    # cover frame is a paid feature on some plans: retry, then drop the frame.
    for attempt in range(6):
        try:
            res = gql(key, CREATE_POST, {"input": inp})["createPost"]
        except BufferError as e:
            res, last = None, str(e)
        if res and res.get("post"):
            return res["post"]["id"]
        if res:
            last = f"{res.get('__typename')}: {res.get('message')}"
        if attempt == 2 and "metadata" in video:
            video.pop("metadata")
        time.sleep(10)
    raise BufferError(f"Buffer would not create the {service} post: {last}")


def thumbnail_ms(entry):
    """Cover frame: inside the half-second title card that opens every Reel,
    which is the designed cover. (Buffer's free plan ignores this and
    Instagram takes the first frame, which is the same card.)"""
    return 200


BUFFER_FALLBACK = ("The study is on the site; only the Reel is missing. Open Buffer "
                   "(publish.buffer.com): a channel may need reconnecting, or the "
                   "free plan's 10 scheduled posts per channel may be full. Close "
                   "this issue once it works and it will report the next failure.")


def publish_buffer(day, live, key, video_out=None):
    problem, org, pick = buffer_problem(key)
    print(f"Buffer connection: {'NOT WORKING: ' + problem if problem else 'working'}")
    for svc, c in pick.items():
        print(f"  {svc}: {c.get('name')}")
    entry = todays_study(day)
    if not entry:
        print(f"No AI-written study dated {day}; nothing to post.")
        return 0
    print(f"Study {entry['index']}: {entry['title']}")
    prior = posted_before(entry)
    if prior:
        print(f"  its Reel already went out ({prior.get('when')}); not posting it twice. "
              f"To post it again on purpose, remove it from scripts/ai-reels-posted.json.")
        return 0
    if not live:
        print("\nTEST RUN: nothing was rendered or posted. The caption would be:\n\n"
              + caption(entry, {"name": "<track>", "author": "<artist>", "licence": "CC BY"}))
        return 0
    if problem:
        print(f"  NOT POSTED: {problem}")
        file_issue_once("Instagram posting is not working",
                        f"Today's Reel could not go out: {problem}.\n\n{BUFFER_FALLBACK}")
        return 0
    try:
        video = video_out or os.path.join(tempfile.gettempdir(), f"study-{entry['index']}.mp4")
        print("  rendering the Reel")
        track = make_video(entry, video)
        text = caption(entry, track)
        asset = buffer_upload(key, org, video)
        print(f"  uploaded to Buffer: asset {asset}")
        pid = buffer_post(key, pick["instagram"]["id"], "instagram", asset, text,
                          thumbnail_ms(entry))
        print(f"  scheduled on Instagram via Buffer (post {pid}), going out in about 5 minutes")
        mark_posted(entry, "Buffer")
    except (BufferError, SystemExit, Exception) as e:  # noqa: BLE001
        print(f"  NOT POSTED: {e}")
        file_issue_once("Instagram posting is not working",
                        f"Posting the Reel for study {entry['index']} through Buffer failed:"
                        f"\n\n```\n{e}\n```\n\n{BUFFER_FALLBACK}")
        return 0
    if "facebook" in pick:
        try:
            pid = buffer_post(key, pick["facebook"]["id"], "facebook", asset, text, None)
            print(f"  scheduled on Facebook via Buffer (post {pid})")
        except BufferError as e:
            print(f"  Facebook failed (Instagram already scheduled): {e}")
    return 0


FALLBACK = ("The study is on the site; only the Instagram and Facebook Reel are "
            "missing. If Meta has blocked the developer account again, the "
            "fallback is a scheduling service (option 2). Close this issue once "
            "posting works and it will report the next failure.")


def publish(day, live, only_at_hour=None, video_out=None):
    if only_at_hour is not None:
        try:
            from zoneinfo import ZoneInfo
            now = datetime.datetime.now(ZoneInfo("America/New_York"))
            if now.hour != only_at_hour:
                print(f"{now:%H:%M} Eastern is not {only_at_hour:02d}:00; this is "
                      f"the other daylight-saving cron. Nothing to do.")
                return 0
        except Exception:  # noqa: BLE001
            pass
    # Buffer when it is set up: Meta has blocked the direct route.
    if os.environ.get("BUFFER_API_KEY"):
        return publish_buffer(day, live, os.environ["BUFFER_API_KEY"], video_out)
    print("Buffer: not set up (no BUFFER_API_KEY secret), so trying Meta directly.")
    token, ig_user = os.environ.get("IG_ACCESS_TOKEN"), os.environ.get("IG_USER_ID")
    problem = token_problem(token) or (None if ig_user else "IG_USER_ID is not set")
    print(f"Meta connection: {'NOT WORKING: ' + problem if problem else 'working'}")
    if not problem:
        try:
            print(f"  posts would go to @{api(ig_user, {'fields': 'username'}, token=token).get('username')}")
        except MetaError as e:
            problem = str(e)
            print(f"  but the Instagram account cannot be read: {e}")

    entry = todays_study(day)
    if not entry:
        print(f"No AI-written study dated {day}; nothing to post.")
        return 0
    print(f"Study {entry['index']}: {entry['title']}")
    prior = posted_before(entry)
    if prior:
        print(f"  its Reel already went out ({prior.get('when')}); not posting it twice. "
              f"To post it again on purpose, remove it from scripts/ai-reels-posted.json.")
        return 0
    if not live:
        print("\nTEST RUN: nothing was rendered or posted. The caption would be:\n\n"
              + caption(entry, {"name": "<track>", "author": "<artist>", "licence": "CC BY"}))
        return 0
    if problem:
        print(f"  NOT POSTED: {problem}")
        file_issue_once("Instagram posting is not working",
                        f"Today's Reel could not go out: {problem}.\n\n{FALLBACK}")
        return 0

    url = f"{BASE_URL}/studies/{slug_for(entry)}.html"
    cover = card_url(entry)
    try:
        if already_posted(ig_user, token, url):
            print("  already on Instagram; not posting twice")
            return 0
        if not wait_for(cover):
            raise MetaError(f"the cover {cover} is not live on the site")
        video = video_out or os.path.join(tempfile.gettempdir(), f"study-{entry['index']}.mp4")
        print("  rendering the Reel")
        track = make_video(entry, video)
        text = caption(entry, track)
        media = post_instagram(ig_user, token, video, cover, text)
        print(f"  posted to Instagram: {media}")
        mark_posted(entry, "Meta")
    except (MetaError, SystemExit, Exception) as e:  # noqa: BLE001
        print(f"  NOT POSTED: {e}")
        file_issue_once("Instagram posting is not working",
                        f"Posting the Reel for study {entry['index']} failed:\n\n"
                        f"```\n{e}\n```\n\n{FALLBACK}")
        return 0
    # Instagram has gone out; a Facebook failure must not undo or repeat it.
    try:
        print(f"  posted to Facebook: {post_facebook(token, video, text)}")
    except MetaError as e:
        print(f"  Facebook failed (Instagram already posted): {e}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["make", "publish", "preview"],
                    help="preview: render the day's Reel to --out and post nothing")
    ap.add_argument("--out", help="preview: where to write the .mp4")
    ap.add_argument("--day", help="YYYY-MM-DD; default today, as the build sees it")
    ap.add_argument("--live", action="store_true", help="publish: actually post")
    ap.add_argument("--only-at-hour", type=int, default=None)
    args = ap.parse_args()
    day = args.day or eastern_today().isoformat()
    if args.step == "make":
        return make(day)
    if args.step == "preview":
        entry = todays_study(day)
        if not entry:
            raise SystemExit(f"No AI-written study dated {day}.")
        out = args.out or f"study-{entry['index']}.mp4"
        track = make_video(entry, out)
        print(f"wrote {out}\n\n" + caption(entry, track))
        return 0
    return publish(day, args.live, args.only_at_hour)


if __name__ == "__main__":
    sys.exit(main())
