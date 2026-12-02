"""Call4Agents explainer video (1 Dec 2026 order). PRIVATE until the main session's review.

One command renders all four cuts, their captions (.srt) and poster frames:
    .venv/Scripts/python.exe src/make_video.py            (from video_1dec/; see RENDER.md)
Options: --only master_6fw,short_5fw   --runs <runs folder>   --fast (preview: 12 fps, no audio)

Every number on screen comes from data.py, which counts the saved run records in
c4a-finding/runs_2026-12-01/ and stops the render if any count differs from the numbers signed in
c4a-company/launch_2dec/SIGNOFF.md. Every sentence on screen is in the SCENES text below and in SCRIPT.md.
Frames are drawn with Pillow, sound is synthesised by audio.py, ffmpeg (from imageio-ffmpeg) encodes.
"""
import argparse
import json
import math
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))   # works with python -I too
import audio
import data

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                       # video_1dec/
FONTS = HERE / "fonts"
BUILD = ROOT / "build"
FPS = 30

# ---------------------------------------------------------------- brand tokens (marketing/brand/BRAND.md)
INK, PAPER = (21, 23, 26), (243, 239, 230)
SLATE, SLATE_D = (94, 102, 112), (138, 146, 156)
RED, GREEN, AMBER_T = (200, 40, 60), (31, 122, 77), (138, 90, 18)       # on paper (amber text colour)
RED_D, GREEN_D, AMBER_D = (255, 99, 112), (72, 214, 140), (242, 184, 75)  # on ink
PANEL, PANEL_LINE = (30, 33, 37), (56, 60, 66)
TXT_D = (236, 233, 225)
DIM_SQ = (46, 50, 56)


@lru_cache(None)
def F(kind, size):
    name = {"serif": "DMSerifDisplay-Regular.ttf", "mono": "IBMPlexMono-Regular.ttf",
            "monom": "IBMPlexMono-Medium.ttf", "monob": "IBMPlexMono-Bold.ttf"}[kind]
    return ImageFont.truetype(str(FONTS / name), size)


# ---------------------------------------------------------------- helpers
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def back(x):
    x = clamp(x)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def mixc(c1, c2, a):
    a = clamp(a)
    return tuple(int(c1[i] + (c2[i] - c1[i]) * a) for i in range(3))


def typed(s, t, cps=40):
    return s[: max(0, int(t * cps))]


def tw(d, s, f):
    return d.textlength(s, font=f)


def wrap(d, s, f, maxw):
    words, lines, cur = s.split(" "), [], ""
    for w in words:
        nxt = (cur + " " + w).strip()
        if tw(d, nxt, f) <= maxw or not cur:
            cur = nxt
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def wrap_items(d, items, f, maxw, sep=" · "):
    """Wrap a list of names so no line starts or ends with the separator."""
    lines, cur = [], ""
    for it in items:
        nxt = it if not cur else cur + sep + it
        if tw(d, nxt, f) <= maxw or not cur:
            cur = nxt
        else:
            lines.append(cur)
            cur = it
    if cur:
        lines.append(cur)
    return lines


def text_in(d, xy, s, f, col, bg, t, dur=0.35, dy=18, anchor="la"):
    """Text that fades and slides up into place starting at t=0."""
    if t < 0:
        return
    a = ease(t / dur)
    x, y = xy
    d.text((x, y + (1 - a) * dy), s, font=f, fill=mixc(bg, col, a), anchor=anchor)


def center_in(d, W, y, s, f, col, bg, t, dur=0.35):
    text_in(d, (W / 2, y), s, f, col, bg, t, dur, anchor="ma")


def stamp(im, text, color, cx, cy, t, size=64, angle=-8):
    """A rubber stamp that lands at t=0 (adapted from marketing/trailer/make_trailer.py)."""
    if t < 0:
        return
    f = F("monob", size)
    tmp = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    w = tmp.textlength(text, font=f)
    sw, sh = int(w + size * 1.1), int(size * 2.0)
    st = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    sd = ImageDraw.Draw(st)
    sd.rounded_rectangle([4, 4, sw - 5, sh - 5], radius=int(size * 0.2), outline=color + (255,), width=max(5, size // 8))
    sd.text((sw / 2, sh / 2), text, font=f, fill=color + (255,), anchor="mm")
    k = 1.0 + 0.7 * (1 - ease(t / 0.22))
    st = st.resize((max(1, int(sw * k)), max(1, int(sh * k))), Image.LANCZOS).rotate(angle, expand=True, resample=Image.BICUBIC)
    al = st.split()[3].point(lambda v: int(v * min(1.0, t / 0.1)))
    st.putalpha(al)
    im.paste(st, (int(cx - st.width / 2), int(cy - st.height / 2)), st)


def logo(im, x, y, s):
    """The brand mark (marketing/brand/logo-mark.svg geometry, 128-unit box), drawn at size s."""
    k = s / 128
    big = 4
    L = Image.new("RGBA", (s * big, s * big), (0, 0, 0, 0))
    d = ImageDraw.Draw(L)
    K = k * big
    d.rounded_rectangle([0, 0, 128 * K, 128 * K], radius=24 * K, fill=INK)
    cx, cy, r = 78 * K, 52 * K, 30 * K
    seg = 13  # dashes on the red coin
    for i in range(int(360 / seg * 0.999)):
        a0 = i * seg
        d.arc([cx - r, cy - r, cx + r, cy + r], a0, a0 + seg * 0.55, fill=RED_D, width=int(5 * K))
    d.line([58 * K, 32 * K, 98 * K, 72 * K], fill=RED_D, width=int(5 * K))
    d.ellipse([(52 - 32) * K, (76 - 32) * K, (52 + 32) * K, (76 + 32) * K], fill=GREEN_D)
    w = int(7 * K)
    d.line([45 * K, 64 * K, 55 * K, 58 * K], fill=INK, width=w)
    d.line([55 * K, 58 * K, 55 * K, 94 * K], fill=INK, width=w)
    d.line([45 * K, 94 * K, 65 * K, 94 * K], fill=INK, width=w)
    L = L.resize((s, s), Image.LANCZOS)
    im.paste(L, (int(x), int(y)), L)


def wordmark(d, x, y, size, anchor_center=True, color=INK, four=GREEN):
    f = F("monob", size)
    parts = [("call", color), ("4", four), ("agents", color)]
    total = sum(tw(d, p, f) for p, _ in parts)
    cx = x - total / 2 if anchor_center else x
    for p, c in parts:
        d.text((cx, y), p, font=f, fill=c)
        cx += tw(d, p, f)


def icon(d, kind, cx, cy, r, col, bg, a=1.0):
    """Simple drawn icons (no icon font needed)."""
    c = mixc(bg, col, a)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=max(3, int(r * 0.12)))
    w = max(4, int(r * 0.16))
    if kind == "ask":
        d.text((cx, cy + 2), "?", font=F("monob", int(r * 1.15)), fill=c, anchor="mm")
    elif kind == "yes":
        d.line([cx - r * 0.45, cy + r * 0.02, cx - r * 0.1, cy + r * 0.38, cx + r * 0.5, cy - r * 0.38], fill=c, width=w, joint="curve")
    elif kind == "pay":
        d.text((cx, cy + 2), "10", font=F("monob", int(r * 0.8)), fill=c, anchor="mm")
    elif kind == "kill":
        pts = [(cx + r * 0.15, cy - r * 0.62), (cx - r * 0.35, cy + r * 0.08), (cx + r * 0.02, cy + r * 0.08),
               (cx - r * 0.18, cy + r * 0.62), (cx + r * 0.38, cy - r * 0.12), (cx + r * 0.0, cy - r * 0.12)]
        d.polygon(pts, fill=c)
    elif kind == "resume":
        rr = r * 0.48
        d.arc([cx - rr, cy - rr, cx + rr, cy + rr], 40, 330, fill=c, width=w)
        ax, ay = cx + rr * math.cos(math.radians(40)), cy + rr * math.sin(math.radians(40))
        d.polygon([(ax + r * 0.22, ay - r * 0.02), (ax - r * 0.2, ay - r * 0.05), (ax + r * 0.05, ay - r * 0.38)], fill=c)
    elif kind == "stop":
        s = r * 0.36
        d.rectangle([cx - s, cy - s, cx + s, cy + s], fill=c)


def grid(d, n_total, n_lit, col, x0, y0, cols, cell, gap, t, dur, dim=DIM_SQ):
    lit = int(math.ceil(n_total * ease(t / dur))) if t > 0 else 0
    for i in range(n_total):
        r, c = divmod(i, cols)
        x, y = x0 + c * (cell + gap), y0 + r * (cell + gap)
        on = i < lit and i < n_lit
        d.rounded_rectangle([x, y, x + cell, y + cell], radius=max(2, cell // 6), fill=col if on else dim)


# ---------------------------------------------------------------- the words (every sentence the video shows)
def words(nfw, c):
    six = nfw == 6
    return dict(
        tag="A TEST  ·  stub model  ·  fake bank  ·  real process kill",
        hook1="We crashed an AI agent right after",
        hook1b="an approved payment.",
        hook2="On resume, it paid twice.",
        cap_hook="A test, not a real incident: a stub model, a fake bank (a file), a real process kill.",
        steps=[("ask", "Agent asks: pay 10 to alice", "stub model with scripted answers"),
               ("yes", "A person says yes", "the framework's approval step"),
               ("pay", "Tool pays 10 to alice", "fake bank: a line in payments.txt"),
               ("kill", "Process hard-killed", "right after the payment, no cleanup"),
               ("resume", "Resumed as the docs describe", "the approved call runs again")],
        steps_g5=("resume", "Resumed the same way", "Call4Agents: it may already have run"),
        cap_run=["1. The agent asks to pay 10 to alice. Its model is a stub with scripted answers.",
                 "2. A person approves the payment.",
                 "3. The tool pays. The bank is fake: each payment is a line in a file.",
                 "4. We hard-kill the process right after the payment, before the framework saves anything.",
                 "5. We resume it the way the framework's docs describe. The approved call runs again.",
                 "Paid twice. Not a bug report: this is documented at-least-once behaviour."],
        documented="documented at-least-once behaviour",
        head=[f"We crashed an agent on {nfw} frameworks", "right after an approved payment.",
              "On resume, every one paid twice."],
        total_line=f"Crash runs: {c['crash2']} of {c['crashN']} paid twice   ·   no crash: {c['ctrl1']} of {c['ctrlN']} paid once",
        setup=(f"{c['crash2']} of {c['crashN']} crash runs, 30 Nov 2026 versions (newest on PyPI that day), stub models, "
               f"a fake bank (a file), one Windows machine, each resumed the way its docs describe. "
               f"Controls with no crash: 1 payment in {c['ctrl1']} of {c['ctrlN']}."),
        cap_proof=[f"We ran the same test on {nfw} agent frameworks.",
                   f"{c['crash2']} of {c['crashN']} crash runs paid twice. Without a crash, {c['ctrl1']} of {c['ctrlN']} paid once.",
                   "Versions newest on PyPI on 30 Nov 2026. Stub models, a fake bank, one Windows machine."],
        g_head="Same run. Call4Agents on the payment tool.",
        code=[("import", " call4agents ", "as", " c4a"),
              ("pay = c4a.effect(pay, name=", '"pay"', ", approval=", "True)"),
              ("c4a.approve(", '"pay"', ", amount=10, to=", '"alice")'),
              ],
        code_comment="# the person's yes, bound to these arguments",
        cap_code="Same agent, same crash. Now Call4Agents wraps the payment tool and records the person's yes.",
        g_tag="WITH CALL4AGENTS 0.7.3",
        u_tag="NO GUARD  ·  framework default",
        doubt="in doubt: it may already have run",
        stopped="The resume stopped; a person decides.",
        cap_grun=["Ask, yes, pay, hard-kill: the same steps as before.",
                  "On resume, Call4Agents sees the payment may already have run. It does not pay again.",
                  "The resume stopped; a person decides. One payment."],
        g_count1="With Call4Agents 0.7.3 on the same tool:",
        g_big=f"{c['g_crash1']} of {c['g_crashN']}",
        g_count2="crash runs made 1 payment.",
        g_note=f"It does not finish the payment by itself.   Controls: {c['g_ctrl1']} of {c['g_ctrlN']} paid once.",
        cap_gcount=[f"With Call4Agents 0.7.3 on the same tool: 1 payment in {c['g_crash1']} of {c['g_crashN']} crash runs.",
                    f"It does not finish the payment by itself. Controls with no crash: {c['g_ctrl1']} of {c['g_ctrlN']} paid once."],
        cta_head="Crash-test your own agent.",
        cmds=["pip install call4agents", "call4agents crashtest --demo", "call4agents crashtest your_agent.py --test-accounts"],
        cta_note="crash test is experimental  ·  use test accounts, never real ones",
        url="github.com/salahmakboul/call4agents",
        cap_cta=["Try it on your own agent: install it, then run the crash test demo.",
                 "Point it at your agent script, with test accounts, never real ones. Open source on GitHub."],
        tagline=[("One yes.", "ink"), ("One payment.", "green"), ("Even after a crash.", "ink")],
        end_foot="Numbers: saved run records, measured 30 Nov 2026  ·  Call4Agents 0.7.3  ·  stub models, fake bank, one Windows machine",
        end_srt="Call4Agents. One yes. One payment. Even after a crash.",
        # short cut
        s_cap_hook="A test: stub model, fake bank, real process kill.",
        s_cap_run=["The agent asks to pay. A person says yes. It pays.",
                   "We hard-kill it, then resume it as the docs describe. It pays again."],
        s_on=f"On {nfw} agent frameworks:",
        s_big=f"{c['crash2']} of {c['crashN']}",
        s_sub="crash runs paid twice.",
        s_names=" · ".join(n for n, _ in data.FRAMEWORKS[:nfw]),
        s_ctrl=f"No crash: {c['ctrl1']} of {c['ctrlN']} paid once.",
        s_cap_proof=f"Versions newest on PyPI on 30 Nov 2026. Documented at-least-once behaviour, not a bug report.",
        s_g1="With Call4Agents 0.7.3:",
        s_gsub="crash runs made 1 payment.",
        s_cap_g=f"Same tool, same crash: 1 payment in {c['g_crash1']} of {c['g_crashN']}. The resume stopped; a person decides.",
        s_cap_cta="Crash-test your own agent, with test accounts.",
    )


# ---------------------------------------------------------------- scene machinery
class Scene:
    def __init__(self, dur, draw, bg, caps=(), sfx=(), bar=True):
        self.dur, self.draw, self.bg, self.caps, self.sfx, self.bar = dur, draw, bg, list(caps), list(sfx), bar


def caption_bar(im, text, W, H, size, a):
    if not text or a <= 0:
        return
    d = ImageDraw.Draw(im, "RGBA")
    f = F("monom", size)
    lines = wrap(d, text, f, W - 2 * int(size * 1.6))
    lh = int(size * 1.32)
    h = lh * len(lines) + int(size * 0.9)
    y0 = H - h - int(size * 0.55)
    maxw = max(tw(d, l, f) for l in lines)
    x0 = (W - maxw) / 2 - size * 0.7
    d.rounded_rectangle([x0, y0, W - x0, y0 + h], radius=int(size * 0.35), fill=INK + (int(235 * a),))
    for i, l in enumerate(lines):
        d.text((W / 2, y0 + size * 0.42 + i * lh), l, font=f, fill=mixc(INK, (250, 248, 242), a), anchor="ma")


# ---------------------------------------------------------------- MASTER scenes (1920x1080)
def m_hook(Wd):
    def draw(t, im, d, W, H):
        text_in(d, (110, 110), Wd["tag"], F("monom", 36), SLATE, PAPER, t - 0.1)
        center_in(d, W, 300, Wd["hook1"], F("serif", 104), INK, PAPER, t - 0.25, 0.4)
        center_in(d, W, 430, Wd["hook1b"], F("serif", 104), INK, PAPER, t - 0.55, 0.4)
        if t > 2.0:
            a = back((t - 2.0) / 0.45)
            f = F("serif", int(120 * (0.85 + 0.15 * a)))
            d.text((W / 2, 610), Wd["hook2"], font=f, fill=mixc(PAPER, RED, clamp((t - 2.0) / 0.2)), anchor="ma")
    return Scene(4.5, draw, PAPER, caps=[(0.3, 4.5, Wd["cap_hook"])], sfx=[(0.25, "pop"), (2.0, "stamp")])


def run_scene_master(Wd, guarded, short_beats=False):
    """Steps on the left, the fake bank's ledger on the right. Beat times in seconds from scene start."""
    if not guarded:
        B = dict(ask=0.3, yes=2.8, pay=5.2, kill=7.6, resume=10.4, pay2=11.6, out=12.6, end=16.5)
        caps = list(zip([0.0, 2.7, 5.1, 7.5, 10.3, 13.0], [2.7, 5.1, 7.5, 10.3, 13.0, 16.5], Wd["cap_run"]))
    else:
        B = dict(ask=0.2, yes=0.9, pay=1.6, kill=2.6, resume=4.6, doubt=5.6, out=8.2, end=11.0)
        caps = list(zip([0.0, 4.6, 8.2], [4.6, 8.2, 11.0], Wd["cap_grun"]))
    steps = list(Wd["steps"])
    if guarded:
        steps[4] = Wd["steps_g5"]
    order = ["ask", "yes", "pay", "kill", "resume"]

    def draw(t, im, d, W, H):
        fx = {}
        tag = Wd["g_tag"] if guarded else Wd["u_tag"]
        text_in(d, (110, 52), tag, F("monom", 36), GREEN_D if guarded else SLATE_D, INK, t)
        # steps
        for i, (kind, title, sub) in enumerate(steps):
            t0 = B[order[i]]
            y = 165 + i * 138
            if t < t0:
                continue
            col = TXT_D
            icol = {"ask": SLATE_D, "yes": GREEN_D, "pay": TXT_D, "kill": RED_D, "resume": AMBER_D if guarded else TXT_D}[kind]
            a = ease((t - t0) / 0.3)
            icon(d, kind, 160, y + 40, 40 * (0.6 + 0.4 * back((t - t0) / 0.35)), icol, INK, a)
            text_in(d, (228, y), title, F("monom", 48), col, INK, t - t0)
            text_in(d, (228, y + 60), sub, F("mono", 34), AMBER_D if (guarded and kind == "resume") else SLATE_D, INK, t - t0 - 0.15)
        # ledger
        lx, ly, rx, ry = 1080, 150, 1820, 830
        d.rounded_rectangle([lx, ly, rx, ry], radius=20, fill=PANEL, outline=PANEL_LINE, width=3)
        d.text((lx + 36, ly + 30), "fake bank  ·  payments.txt", font=F("monom", 34), fill=SLATE_D)
        rows = [B["pay"]] + ([B["pay2"]] if not guarded else [])
        twice = (not guarded) and t >= B["pay2"]
        for i, pt in enumerate(rows):
            if t < pt:
                continue
            yy = ly + 100 + i * 122
            k = ease((t - pt) / 0.3)
            if guarded:
                col = GREEN_D
            else:
                col = RED_D if twice else TXT_D
            fill = mixc(PANEL, col, 0.16 * k)
            d.rounded_rectangle([lx + 30, yy, rx - 30, yy + 98], radius=12, fill=fill)
            d.text((lx + 60, yy + 49), f"{i + 1}   PAID 10 -> alice", font=F("monob", 50), fill=mixc(PANEL, col, k), anchor="lm")
        if guarded and t >= B["doubt"]:
            yy = ly + 100 + 122
            text_in(d, (lx + 40, yy + 10), Wd["doubt"], F("monom", 32), AMBER_D, PANEL, t - B["doubt"])
            text_in(d, (lx + 40, yy + 58), "not paid again", F("monom", 32), AMBER_D, PANEL, t - B["doubt"] - 0.4)
            for k, l in enumerate(wrap(d, Wd["stopped"], F("monom", 34), rx - lx - 80)):
                text_in(d, (lx + 40, yy + 126 + k * 46), l, F("monom", 34), TXT_D, PANEL, t - B["doubt"] - 1.2)
        if t >= B["out"]:
            stamp(im, "PAID ONCE" if guarded else "PAID TWICE", GREEN_D if guarded else RED_D,
                  (lx + rx) / 2, 650 if not guarded else 720, t - B["out"], size=66)
        if not guarded and t >= B["out"] + 0.6:
            text_in(d, ((lx + rx) / 2, 770), Wd["documented"], F("monom", 32), SLATE_D, PANEL, t - B["out"] - 0.6, anchor="ma")
        # the kill: shake + red flash
        dt = t - B["kill"]
        if 0 <= dt < 0.5:
            fx["shake"] = int(22 * (1 - dt / 0.5) * math.sin(dt * 90))
            fx["flash"] = 0.35 * (1 - dt / 0.5)
        return fx

    sfx = [(B["ask"], "pop"), (B["yes"], "pop"), (B["pay"], "coin"), (B["kill"], "kill"), (B["resume"], "pop")]
    if guarded:
        sfx += [(B["doubt"], "doubt"), (B["out"], "stamp"), (B["out"] + 0.15, "chime")]
    else:
        sfx += [(B["pay2"], "coin"), (B["out"], "stamp")]
    return Scene(B["end"], draw, INK, caps=caps, sfx=sfx), B


def m_proof(Wd, c, nfw):
    fws = data.FRAMEWORKS[:nfw]

    def draw(t, im, d, W, H):
        f = F("serif", 64)
        center_in(d, W, 30, Wd["head"][0], f, TXT_D, INK, t)
        center_in(d, W, 106, Wd["head"][1], f, TXT_D, INK, t - 0.25)
        center_in(d, W, 182, Wd["head"][2], f, RED_D, INK, t - 0.6)
        y0, rh = 286, 58 if nfw == 6 else 68
        for i, (name, key) in enumerate(fws):
            ts = 1.4 + i * 0.55
            if t < ts:
                continue
            y = y0 + i * rh
            n = c["rows"][key]
            text_in(d, (110, y), name, F("monom", 38), TXT_D, INK, t - ts, 0.25, 8)
            grid(d, n, n, RED_D, 730, y + 8, 30, 25, 6, t - ts - 0.15, 0.9)
            if t > ts + 1.05:
                text_in(d, (1690, y), f"{n} of {n}", F("monob", 38), RED_D, INK, t - ts - 1.05, 0.25, 8)
        tt = 1.4 + nfw * 0.55 + 1.2
        yb = y0 + nfw * rh + 14
        text_in(d, (W / 2, yb), Wd["total_line"], F("monob", 38), TXT_D, INK, t - tt, anchor="ma")
        lines = wrap(d, Wd["setup"], F("mono", 30), 1740)
        for k, l in enumerate(lines):
            text_in(d, (W / 2, yb + 60 + k * 38), l, F("mono", 30), SLATE_D, INK, t - tt - 0.6, anchor="ma")
        return {}
    tt = 1.4 + nfw * 0.55 + 1.2
    sfx = [(0.0, "pop")] + [(1.55 + i * 0.55, "tick") for i in range(nfw)] + [(tt, "stamp")]
    caps = [(0.0, 5.0, Wd["cap_proof"][0]), (5.0, 11.0, Wd["cap_proof"][1]), (11.0, 17.0, Wd["cap_proof"][2])]
    return Scene(17.0, draw, INK, caps=caps, sfx=sfx)


def code_card(d, x, y, Wd, t, size, comment=True, maxw=None):
    f = F("mono", size)
    lh = int(size * 1.6)
    KW, STR, TX, CM = (130, 170, 255), AMBER_D, TXT_D, SLATE_D
    styles = [[KW, TX, KW, TX], [TX, STR, TX, KW], [TX, STR, TX, STR]]
    for i, parts in enumerate(Wd["code"]):
        if t < 0.3 + i * 0.5:
            continue
        a = ease((t - 0.3 - i * 0.5) / 0.3)
        cx = x
        for p, col in zip(parts, styles[i]):
            d.text((cx, y + i * lh), p, font=f, fill=mixc(PANEL, col, a))
            cx += tw(d, p, f)
    if comment and t > 1.9:
        d.text((x, y + 3 * lh), Wd["code_comment"], font=f, fill=mixc(PANEL, CM, ease((t - 1.9) / 0.3)))


def m_code(Wd):
    def draw(t, im, d, W, H):
        center_in(d, W, 120, Wd["g_head"], F("serif", 84), TXT_D, INK, t)
        d.rounded_rectangle([240, 300, 1680, 760], radius=22, fill=PANEL, outline=PANEL_LINE, width=3)
        d.text((280, 330), "your_agent.py", font=F("monom", 30), fill=SLATE_D)
        code_card(d, 290, 420, Wd, t, 44)
        return {}
    return Scene(4.5, draw, INK, caps=[(0.0, 4.5, Wd["cap_code"])], sfx=[(0.3, "pop"), (0.8, "tick"), (1.3, "tick")])


def m_gcount(Wd, c):
    def draw(t, im, d, W, H):
        center_in(d, W, 70, Wd["g_count1"], F("serif", 72), TXT_D, INK, t)
        if t > 0.4:
            a = back((t - 0.4) / 0.45)
            d.text((W / 2, 170), Wd["g_big"], font=F("monob", int(150 * (0.8 + 0.2 * a))),
                   fill=mixc(INK, GREEN_D, clamp((t - 0.4) / 0.2)), anchor="ma")
        center_in(d, W, 350, Wd["g_count2"], F("serif", 72), TXT_D, INK, t - 0.7)
        n = c["g_crashN"]
        cols = 36 if n == 180 else 30
        cell, gap = 30, 8
        gw = cols * (cell + gap) - gap
        grid(d, n, c["g_crash1"], GREEN_D, (W - gw) / 2, 480, cols, cell, gap, t - 1.0, 1.4)
        center_in(d, W, 700, Wd["stopped"], F("monom", 44), AMBER_D, INK, t - 2.6)
        center_in(d, W, 775, Wd["g_note"], F("mono", 34), SLATE_D, INK, t - 3.2)
        return {}
    return Scene(8.0, draw, INK, caps=[(0.0, 4.0, Wd["cap_gcount"][0]), (4.0, 8.0, Wd["cap_gcount"][1])],
                 sfx=[(0.4, "stamp"), (1.0, "tick"), (1.6, "tick"), (2.2, "tick"), (2.6, "chime")])


def m_cta(Wd):
    def draw(t, im, d, W, H):
        center_in(d, W, 70, Wd["cta_head"], F("serif", 96), INK, PAPER, t)
        d.rounded_rectangle([160, 240, 1760, 600], radius=24, fill=INK)
        f = F("monom", 42)
        for i, cmd in enumerate(Wd["cmds"]):
            t0 = 0.5 + i * 1.3
            if t < t0:
                continue
            d.text((210, 290 + i * 100), "$ ", font=f, fill=GREEN_D)
            d.text((210 + tw(d, "$ ", f), 290 + i * 100), typed(cmd, t - t0, 45), font=f, fill=TXT_D)
        center_in(d, W, 635, Wd["cta_note"], F("mono", 36), SLATE, PAPER, t - 4.4)
        center_in(d, W, 730, Wd["url"], F("monob", 58), INK, PAPER, t - 5.2)
        return {}
    return Scene(11.0, draw, PAPER, caps=[(0.0, 5.5, Wd["cap_cta"][0]), (5.5, 11.0, Wd["cap_cta"][1])],
                 sfx=[(0.5, "tick"), (1.8, "tick"), (3.1, "tick"), (5.2, "pop")])


def m_end(Wd):
    def draw(t, im, d, W, H):
        s = 190
        if t > 0.1:
            a = back((t - 0.1) / 0.5)
            ss = max(8, int(s * (0.7 + 0.3 * a)))
            logo(im, W / 2 - ss / 2 - 330, 150 + (s - ss) / 2, ss)
            wordmark(d, W / 2 - 330 + s / 2 + 40, 195, 104, anchor_center=False)
        f = F("serif", 96)
        x = W / 2 - sum(tw(d, w + " ", f) for w, _ in Wd["tagline"]) / 2
        for i, (w, cn) in enumerate(Wd["tagline"]):
            col = GREEN if cn == "green" else INK
            text_in(d, (x, 480), w, f, col, PAPER, t - 0.6 - i * 0.4)
            x += tw(d, w + " ", f)
        center_in(d, W, 720, Wd["url"], F("monom", 48), INK, PAPER, t - 1.6)
        for k, l in enumerate(wrap(d, Wd["end_foot"], F("mono", 30), 1700)):
            center_in(d, W, 930 + k * 40, l, F("mono", 30), SLATE, PAPER, t - 1.9)
        return {}
    return Scene(5.0, draw, PAPER, caps=[(0.6, 5.0, Wd["end_srt"])], sfx=[(0.1, "pop"), (0.6, "chime")], bar=False)


def master(nfw, c):
    Wd = words(nfw, c)
    run_u, _ = run_scene_master(Wd, False)
    run_g, _ = run_scene_master(Wd, True)
    scenes = [m_hook(Wd), run_u, m_proof(Wd, c, nfw), m_code(Wd), run_g, m_gcount(Wd, c), m_cta(Wd), m_end(Wd)]
    moods = ["minor", "minor", "minor", "major", "major", "major", "major", "major"]
    energy = [1, 1, 2, 1, 1, 2, 2, 1]
    return scenes, moods, energy, 52, Wd


# ---------------------------------------------------------------- SHORT scenes (1080x1080)
def s_hook(Wd):
    def draw(t, im, d, W, H):
        text_in(d, (W / 2, 80), Wd["tag"].replace("  ·  ", " · "), F("monom", 30), SLATE, PAPER, t - 0.1, anchor="ma")
        f = F("serif", 84)
        for i, l in enumerate(["We crashed an AI agent", "right after an", "approved payment."]):
            center_in(d, W, 200 + i * 100, l, f, INK, PAPER, t - 0.2 - i * 0.2, 0.35)
        if t > 1.5:
            a = back((t - 1.5) / 0.45)
            ff = F("serif", int(96 * (0.85 + 0.15 * a)))
            d.text((W / 2, 560), "On resume,", font=ff, fill=mixc(PAPER, RED, clamp((t - 1.5) / 0.2)), anchor="ma")
            d.text((W / 2, 670), "it paid twice.", font=ff, fill=mixc(PAPER, RED, clamp((t - 1.5) / 0.2)), anchor="ma")
    return Scene(3.4, draw, PAPER, caps=[(0.2, 3.4, Wd["s_cap_hook"])], sfx=[(0.2, "pop"), (1.5, "stamp")])


def s_run(Wd):
    B = dict(ask=0.2, yes=1.2, pay=2.2, kill=3.4, resume=4.8, pay2=5.6, out=6.4, end=8.3)
    steps = Wd["steps"]
    order = ["ask", "yes", "pay", "kill", "resume"]
    short_titles = ["Asks: pay 10 to alice", "A person says yes", "Pays (fake bank)", "Process hard-killed", "Resumed as docs describe"]

    def draw(t, im, d, W, H):
        fx = {}
        text_in(d, (60, 40), Wd["u_tag"], F("monom", 30), SLATE_D, INK, t)
        for i, (kind, _, _) in enumerate(steps):
            t0 = B[order[i]]
            if t < t0:
                continue
            y = 110 + i * 84
            icol = {"ask": SLATE_D, "yes": GREEN_D, "pay": TXT_D, "kill": RED_D, "resume": TXT_D}[kind]
            icon(d, kind, 100, y + 30, 30 * (0.6 + 0.4 * back((t - t0) / 0.35)), icol, INK, ease((t - t0) / 0.3))
            text_in(d, (152, y + 6), short_titles[i], F("monom", 44), TXT_D, INK, t - t0)
        lx, ly, rx, ry = 60, 545, W - 60, 845
        d.rounded_rectangle([lx, ly, rx, ry], radius=18, fill=PANEL, outline=PANEL_LINE, width=3)
        d.text((lx + 30, ly + 20), "fake bank · payments.txt", font=F("monom", 30), fill=SLATE_D)
        twice = t >= B["pay2"]
        for i, pt in enumerate([B["pay"], B["pay2"]]):
            if t < pt:
                continue
            yy = ly + 75 + i * 105
            k = ease((t - pt) / 0.3)
            col = RED_D if twice else TXT_D
            d.rounded_rectangle([lx + 24, yy, rx - 24, yy + 88], radius=10, fill=mixc(PANEL, col, 0.16 * k))
            d.text((lx + 50, yy + 44), f"{i + 1}  PAID 10 -> alice", font=F("monob", 50), fill=mixc(PANEL, col, k), anchor="lm")
        if t >= B["out"]:
            stamp(im, "PAID TWICE", RED_D, W - 230, 330, t - B["out"], size=50)
        dt = t - B["kill"]
        if 0 <= dt < 0.5:
            fx["shake"] = int(18 * (1 - dt / 0.5) * math.sin(dt * 90))
            fx["flash"] = 0.35 * (1 - dt / 0.5)
        return fx
    caps = [(0.0, 3.4, Wd["s_cap_run"][0]), (3.4, 8.3, Wd["s_cap_run"][1])]
    sfx = [(B["ask"], "pop"), (B["yes"], "pop"), (B["pay"], "coin"), (B["kill"], "kill"), (B["resume"], "pop"),
           (B["pay2"], "coin"), (B["out"], "stamp")]
    return Scene(B["end"], draw, INK, caps=caps, sfx=sfx)


def s_proof(Wd, c, nfw):
    def draw(t, im, d, W, H):
        center_in(d, W, 40, Wd["s_on"], F("serif", 64), TXT_D, INK, t)
        if t > 0.3:
            a = back((t - 0.3) / 0.45)
            d.text((W / 2, 120), Wd["s_big"], font=F("monob", int(140 * (0.8 + 0.2 * a))),
                   fill=mixc(INK, RED_D, clamp((t - 0.3) / 0.2)), anchor="ma")
        center_in(d, W, 285, Wd["s_sub"], F("serif", 64), TXT_D, INK, t - 0.5)
        n = c["crashN"]
        cols = 20 if n == 140 else 22
        cell, gap = 26, 8
        gw = cols * (cell + gap) - gap
        grid(d, n, c["crash2"], RED_D, (W - gw) / 2, 380, cols, cell, gap, t - 0.8, 1.2)
        rows = math.ceil(n / cols)
        yb = 380 + rows * (cell + gap) + 14
        names = wrap_items(d, Wd["s_names"].split(" · "), F("monom", 28), W - 80)
        for k, l in enumerate(names):
            center_in(d, W, yb + k * 38, l, F("monom", 28), SLATE_D, INK, t - 1.6)
        nl = len(names)
        center_in(d, W, yb + nl * 38 + 10, Wd["s_ctrl"], F("monob", 36), TXT_D, INK, t - 2.2)
        center_in(d, W, yb + nl * 38 + 60, "stub models · fake bank (a file) · one Windows machine", F("mono", 27), SLATE_D, INK, t - 2.6)
        return {}
    return Scene(7.0, draw, INK, caps=[(0.0, 7.0, Wd["s_cap_proof"])], sfx=[(0.3, "stamp"), (0.9, "tick"), (1.4, "tick")])


def s_guard(Wd, c):
    def draw(t, im, d, W, H):
        center_in(d, W, 40, Wd["s_g1"], F("serif", 64), TXT_D, INK, t)
        if t > 0.3:
            a = back((t - 0.3) / 0.45)
            d.text((W / 2, 120), Wd["g_big"], font=F("monob", int(140 * (0.8 + 0.2 * a))),
                   fill=mixc(INK, GREEN_D, clamp((t - 0.3) / 0.2)), anchor="ma")
        center_in(d, W, 285, Wd["s_gsub"], F("serif", 64), TXT_D, INK, t - 0.5)
        n = c["g_crashN"]
        cols = 20 if n == 180 else 25
        cell, gap = 30, 8
        gw = cols * (cell + gap) - gap
        grid(d, n, c["g_crash1"], GREEN_D, (W - gw) / 2, 390, cols, cell, gap, t - 0.8, 1.2)
        rows = math.ceil(n / cols)
        yb = 390 + rows * (cell + gap) + 24
        center_in(d, W, yb, Wd["stopped"], F("monob", 38), AMBER_D, INK, t - 2.0)
        return {}
    return Scene(6.0, draw, INK, caps=[(0.0, 6.0, Wd["s_cap_g"])], sfx=[(0.3, "stamp"), (0.9, "tick"), (2.0, "chime")])


def s_cta(Wd):
    def draw(t, im, d, W, H):
        if t > 0.05:
            a = back((t - 0.05) / 0.5)
            ss = max(8, int(130 * (0.7 + 0.3 * a)))
            logo(im, W / 2 - ss / 2, 50 + (130 - ss) / 2, ss)
        wordmark(d, W / 2, 200, 64)
        d.rounded_rectangle([50, 320, W - 50, 560], radius=20, fill=INK)
        f = F("monom", 44)
        for i, cmd in enumerate(Wd["cmds"][:2]):
            t0 = 0.3 + i * 0.9
            if t < t0:
                continue
            d.text((90, 360 + i * 100), "$ ", font=f, fill=GREEN_D)
            d.text((90 + tw(d, "$ ", f), 360 + i * 100), typed(cmd, t - t0, 50), font=f, fill=TXT_D)
        center_in(d, W, 600, Wd["url"], F("monob", 44), INK, PAPER, t - 1.6)
        center_in(d, W, 680, "One yes. One payment. Even after a crash.", F("serif", 52), GREEN, PAPER, t - 2.0)
        return {}
    return Scene(4.6, draw, PAPER, caps=[(0.0, 4.6, Wd["s_cap_cta"])], sfx=[(0.05, "pop"), (0.3, "tick"), (1.2, "tick"), (2.0, "chime")])


def short(nfw, c):
    Wd = words(nfw, c)
    scenes = [s_hook(Wd), s_run(Wd), s_proof(Wd, c, nfw), s_guard(Wd, c), s_cta(Wd)]
    moods = ["minor", "minor", "minor", "major", "major"]
    energy = [1, 1, 2, 2, 1]
    return scenes, moods, energy, 42, Wd


# ---------------------------------------------------------------- render
TRANS = 0.35


def timeline(scenes):
    starts, t = [], 0.0
    for s in scenes:
        starts.append(t)
        t += s.dur
    return starts, t


def render(name, scenes, moods, energy, cap_size, W, H, out_dir: Path, fast=False):
    starts, total = timeline(scenes)
    caps = []
    for s, st in zip(scenes, starts):
        for a, b, txt in s.caps:
            caps.append((st + a, st + b, txt, s.bar))
    sfx = []
    for s, st in zip(scenes, starts):
        sfx += [(st + a, n) for a, n in s.sfx]
    sfx += [(st, "whoosh") for st in starts[1:]]
    fps = 12 if fast else FPS
    mp4 = out_dir / f"{name}.mp4"
    silent = BUILD / f"{name}_video.mp4"
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    p = subprocess.Popen([ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                          "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                          "-pix_fmt", "yuv420p", "-r", str(fps), str(silent if not fast else mp4)], stdin=subprocess.PIPE)
    n_frames = int(round(total * fps))
    prev_last = None
    cur = -1
    last_frame = None
    frames_dir = BUILD / f"{name}_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for fi in range(n_frames):
        tt = fi / fps
        k = max(i for i, st in enumerate(starts) if st <= tt + 1e-9)
        if k != cur:
            prev_last = last_frame
            cur = k
        s, t = scenes[k], tt - starts[k]
        im = Image.new("RGB", (W, H), s.bg)
        d = ImageDraw.Draw(im, "RGBA")
        fx = s.draw(t, im, d, W, H) or {}
        if fx.get("flash"):
            ImageDraw.Draw(im, "RGBA").rectangle([0, 0, W, H], fill=RED_D + (int(255 * fx["flash"]),))
        if fx.get("shake"):
            sh = fx["shake"]
            moved = Image.new("RGB", (W, H), s.bg)
            moved.paste(im, (sh, -sh // 2))
            im = moved
        if prev_last is not None and t < TRANS:
            a = ease(t / TRANS)
            off = int(W * a)
            comp = Image.new("RGB", (W, H))
            comp.paste(prev_last, (-off, 0))
            comp.paste(im, (W - off, 0))
            im = comp
        last_frame_clean = im
        # caption bar (steady, not shaken)
        txt, bar_on = None, True
        for a_, b_, tx, bar in caps:
            if a_ <= tt < b_:
                txt, bar_on, ca, cb = tx, bar, a_, b_
        if txt and bar_on:
            fade = clamp((tt - ca) / 0.2) * clamp((cb - tt) / 0.12)
            im = im.copy()
            caption_bar(im, txt, W, H, cap_size, fade)
        last_frame = last_frame_clean
        p.stdin.write(im.tobytes())
        # sample frames for the review: one per second, plus a poster later
        if fi % fps == 0:
            im.save(frames_dir / f"t{int(tt):03d}.png")
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg (video) failed")
    srt = out_dir / f"{name}.srt"
    write_srt(srt, caps)
    if not fast:
        sections = []
        for s, st, m, e in zip(scenes, starts, moods, energy):
            sections.append((st, st + s.dur, m, e))
        # one bar of silence right at the kill in the long cut: the music cuts out with the process
        st = audio.mix(total, sections, sfx)
        wav = BUILD / f"{name}.wav"
        audio.write_wav(wav, st)
        r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(silent), "-i", str(wav), "-map", "0:v", "-map", "1:a",
                            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                            "-ar", "48000", "-shortest", "-movflags", "+faststart", str(mp4)])
        if r.returncode != 0:
            sys.exit("ffmpeg (mux) failed")
    return dict(file=str(mp4), seconds=total, frames=n_frames, fps=fps, size=f"{W}x{H}", captions=len(caps), sfx=len(sfx))


def fmt_ts(x):
    ms = int(round(x * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(path, caps):
    out = []
    for i, (a, b, txt, _) in enumerate(caps, 1):
        out.append(f"{i}\n{fmt_ts(a)} --> {fmt_ts(b)}\n{txt}\n")
    path.write_text("\n".join(out), encoding="utf-8")


# ---------------------------------------------------------------- posters
def poster(cut, nfw, c, path):
    Wd = words(nfw, c)
    W, H = (1920, 1080) if cut == "master" else (1080, 1080)
    im = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(im, "RGBA")
    sq = cut == "short"
    if sq:
        hf, lines, y, step = F("serif", 76), ["We crashed an AI agent", "right after an approved", "payment. On resume,", "it paid twice."], 36, 84
    else:
        hf, lines, y, step = F("serif", 84), ["We crashed an AI agent right after", "an approved payment.", "On resume, it paid twice."], 36, 96
    for i, l in enumerate(lines):
        red = i == len(lines) - 1
        d.text((W / 2, y + i * step), l, font=hf, fill=RED if red else INK, anchor="ma")
    # two ledger cards: no guard vs with Call4Agents
    if sq:
        boxes = [(50, 392, W - 50, 668), (50, 682, W - 50, 912)]
    else:
        boxes = [(110, 350, 940, 790), (980, 350, 1810, 790)]
    for j, (x0, y0, x1, y1) in enumerate(boxes):
        d.rounded_rectangle([x0, y0, x1, y1], radius=22, fill=INK)
        g = j == 1
        d.text((x0 + 36, y0 + 26), "with Call4Agents 0.7.3" if g else "no guard  ·  crash after the yes",
               font=F("monom", 32), fill=GREEN_D if g else SLATE_D)
        rows = 1 if g else 2
        rh = 80 if sq else 104
        for i in range(rows):
            col = GREEN_D if g else RED_D
            yy = y0 + 80 + i * (rh + 10)
            d.rounded_rectangle([x0 + 30, yy, x1 - 30, yy + rh], radius=12, fill=mixc(INK, col, 0.17))
            d.text((x0 + 60, yy + rh / 2), f"{i + 1}  PAID 10 -> alice", font=F("monob", 44 if sq else 50), fill=col, anchor="lm")
        if g:
            for k, l in enumerate(wrap(d, "in doubt · the resume stopped; a person decides", F("monom", 30), x1 - x0 - 72)):
                d.text((x0 + 36, y0 + 80 + rh + 22 + k * 40), l, font=F("monom", 30), fill=AMBER_D)
    ft = (f"Test: stub models, fake bank (a file), one Windows machine, versions newest on PyPI on 30 Nov 2026.  "
          f"{c['crash2']} of {c['crashN']} crash runs paid twice; with Call4Agents 0.7.3, 1 payment in {c['g_crash1']} of {c['g_crashN']}.")
    fl = wrap(d, ft, F("mono", 28), W - 120)
    for k, l in enumerate(fl):
        d.text((W / 2, (926 if sq else 830) + k * 38), l, font=F("mono", 28), fill=SLATE, anchor="ma")
    if not sq:
        logo(im, 110, 960, 80)
        wordmark(d, 210, 972, 46, anchor_center=False)
    im.save(path)


# ---------------------------------------------------------------- main
CUTS = {"master_6fw": ("master", 6), "short_6fw": ("short", 6), "master_5fw": ("master", 5), "short_5fw": ("short", 5)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(CUTS))
    ap.add_argument("--runs", type=Path, default=data.DEFAULT_RUNS)
    ap.add_argument("--fast", action="store_true", help="preview: 12 fps, no audio, into build/")
    ap.add_argument("--check-only", action="store_true", help="count and compare with SIGNOFF.md, render nothing")
    a = ap.parse_args()
    counts = {n: data.checked(n, a.runs) for n in (6, 5)}
    if a.check_only:
        print("counts match SIGNOFF.md")
        return
    BUILD.mkdir(exist_ok=True)
    out_dir = BUILD if a.fast else ROOT
    report = {}
    for name in a.only.split(","):
        cut, nfw = CUTS[name]
        c = counts[nfw]
        scenes, moods, energy, cap, Wd = (master if cut == "master" else short)(nfw, c)
        W, H = (1920, 1080) if cut == "master" else (1080, 1080)
        info = render(name, scenes, moods, energy, cap, W, H, out_dir, fast=a.fast)
        poster(cut, nfw, c, out_dir / f"{name}_poster.png")
        info["counts"] = {k: v for k, v in c.items() if k not in ("files", "c4a_versions", "dates")}
        info["records_counted"] = len(c["files"])
        report[name] = info
        print(name, json.dumps(info))
    (BUILD / "render_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
