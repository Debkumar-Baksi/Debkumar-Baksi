"""Redraws the generated parts of the profile README.

Standard library only. Repo data is read once, here, and baked into SVG files
that live in this repository, so the README never depends on a live service.
If GitHub can't be reached the script stops before writing anything, and the
last good version stays up.

    python scripts/build.py
"""
import datetime as dt
import html
import json
import os
import re
import urllib.request
from pathlib import Path

USER = "Debkumar-Baksi"
# These have their own hand-made banners, so they are left out of "latest".
FEATURED = {"PROJECT_PROMETHEUS", "tree_file_viewer", "Write_Yourself_A_Git"}
# Add a repo name here to keep it off the README completely.
HIDDEN = {USER}
LATEST = 4

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
AUTO = ASSETS / "auto"
GLYPHS = json.loads((ROOT / "scripts/glyphs.json").read_text(encoding="utf-8"))
ADV = 600  # every glyph is this wide, on a 1000 unit em

THEMES = {
    "dark": dict(fg="#ebe7f5", mu="#a19bb5", ln="#3b3750", ac="#cbbcff", ok="#9fd8bd", card="#181525"),
    "light": dict(fg="#2a1533", mu="#685f78", ln="#cfc8dd", ac="#6a4fc4", ok="#2c7a5a", card="#f5f2fc"),
}
INK, LILAC, CORAL = "#2a1533", "#cbbcff", "#ff9b82"

# language: (on dark, on light)
LANGS = {
    "Python": ("#92bdf0", "#2f66a8"), "Jupyter Notebook": ("#f2bd8c", "#9c5a16"),
    "HTML": ("#f0a596", "#ab432f"), "C": ("#b4c1d6", "#53627c"),
    "C++": ("#efa6cb", "#a33a72"), "Rust": ("#dfb09a", "#8d4d2f"),
    "Java": ("#dfc287", "#80600f"), "JavaScript": ("#e9dc8f", "#766a08"),
    "TypeScript": ("#93cdf0", "#23698f"), "Kotlin": ("#c4a8f5", "#7343b8"),
}
OTHER = ("#9fd8bd", "#2c7a5a")


def lang_colour(lang, theme):
    return LANGS.get(lang, OTHER)[theme == "light"]


# ---------------------------------------------------------------- drawing

class Svg:
    """An SVG whose text is outlines, so it looks the same on every device."""

    def __init__(self, w, h, title, theme, css=""):
        self.w, self.h, self.title, self.css = w, h, title, css
        self.c = THEMES[theme]
        self.used, self.body = {}, []

    def add(self, s):
        self.body.append(s)

    def text(self, s, x, y, size, fill, bold=False, anchor="start", track=0.0, extra=""):
        s = clean(s)
        k, step = size / 1000, ADV + track * 1000
        width = len(s) * step * k
        x -= {"start": 0, "middle": width / 2, "end": width}[anchor]
        font = "b" if bold else "r"
        uses = []
        for i, ch in enumerate(s):
            if ch != " ":
                gid = f"{font}{ord(ch)}"
                self.used[gid] = GLYPHS[font][ch]
                uses.append(f'<use href="#{gid}" x="{i * step:.0f}"/>')
        self.add(f'<g fill="{fill}" transform="translate({x:.1f} {y:.1f}) scale({k:.4g})" {extra}>{"".join(uses)}</g>')
        return width

    def save(self, path):
        defs = "".join(f'<path id="{k}" d="{d}"/>' for k, d in sorted(self.used.items()))
        css = self.css + "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
            f'height="{self.h}" role="img"><title>{html.escape(self.title)}</title><style>{css}</style>'
            f'<defs>{defs}</defs>{"".join(self.body)}</svg>\n', encoding="utf-8", newline="\n")


def clean(s):
    """Drop characters the font has no outline for (emoji, mostly)."""
    s = "".join(ch for ch in s if ch == " " or ch in GLYPHS["r"])
    return " ".join(s.split())


def cut(s, n):
    return s if len(s) <= n else s[: n - 1].rstrip(" -_.,") + "…"


def wrap(s, n, lines):
    """Word wrap to n columns; what doesn't fit in `lines` ends in an ellipsis."""
    out, words = [""], s.split()
    for i, w in enumerate(words):
        trial = f"{out[-1]} {w}".strip()
        if len(trial) <= n:
            out[-1] = trial
        elif not out[-1]:
            out[-1] = cut(w, n)
        elif len(out) < lines:
            out.append(cut(w, n))
        else:
            out[-1] = cut(" ".join([out[-1]] + words[i:]), n)
            break
    return out


def bits(ch):
    return [ord(ch) >> b & 1 for b in range(7, -1, -1)]


def trace(values, x, step, low, high):
    """A square wave through 0/1 (or fractional) values."""
    pts, last = [], None
    for i, v in enumerate(values):
        y = low + (high - low) * v
        if last is None:
            pts.append(f"M{x:.1f} {y:.1f}")
        elif y != last:
            pts.append(f"V{y:.1f}")
        pts.append(f"H{x + (i + 1) * step:.1f}")
        last = y
    return "".join(pts)


# ----------------------------------------------------------------- pieces

def draw_roles(theme, path):
    msg, pad, top, row = "I REBUILD THINGS", 40, 158, 30
    cell = (1200 - 2 * pad) / len(msg)
    mid, reach, h = 567, 46, 460
    css = (
        f".m{{animation:m 14s ease-in-out infinite}}.k{{clip-path:inset(0 0 0 {mid}px);animation:k 14s ease-in-out infinite}}"
        f"@keyframes m{{0%,100%{{transform:translateX(0)}}25%{{transform:translateX(-{reach}px)}}75%{{transform:translateX({reach}px)}}}}"
        f"@keyframes k{{0%,100%{{clip-path:inset(0 0 0 {mid}px)}}25%{{clip-path:inset(0 0 0 {mid - reach}px)}}75%{{clip-path:inset(0 0 0 {mid + reach}px)}}}}"
    )
    s = Svg(1200, h, "Engineer and developer: the same message as a waveform and as bits", theme, css)
    s.add(f'<clipPath id="r"><rect width="1200" height="{h}" rx="22"/></clipPath><g clip-path="url(#r)">')
    # engineer: the signal
    s.add(f'<rect width="1200" height="{h}" fill="{LILAC}"/><g class="m">')
    s.text("engineer", mid - 30, 104, 106, INK, True, "end", -0.05)
    s.add("</g>")
    for r in range(8):
        y = top + r * row
        s.add(f'<path d="{trace([bits(ch)[r] for ch in msg], pad, cell, y + 9, y - 9)}" fill="none" stroke="{INK}" stroke-width="3"/>')
    for i, ch in enumerate(msg):
        s.text(ch, pad + (i + .5) * cell, 430, 38, INK, True, "middle")
    # developer: the bits
    s.add(f'<g class="k"><rect width="1200" height="{h}" fill="{INK}"/><g class="m">')
    s.text("developer", mid + 30, 104, 106, LILAC, True, "start", -0.05)
    s.add("</g>")
    for i, ch in enumerate(msg):
        x = pad + (i + .5) * cell
        for r, b in enumerate(bits(ch)):
            s.text(str(b), x, top + r * row + 9, 26, LILAC, bool(b), "middle", extra="" if b else 'opacity=".5"')
        s.text(ch, x, 430, 38, LILAC, True, "middle")
    s.add("</g>")
    s.add(f'<g class="m"><rect x="{mid - 4}" width="8" height="{h}" fill="{CORAL}"/><circle cx="{mid}" cy="262" r="25" fill="{CORAL}"/>'
          f'<path d="M{mid - 5} 253v18M{mid + 5} 253v18" stroke="{INK}" stroke-width="3"/></g></g>')
    s.save(path)


def draw_results(theme, path):
    s = Svg(1200, 250, "1st of 140+ teams at JIS Ideajam 2025. Top 10 at the TechStorm Hackathon, IIM Calcutta", theme)
    s.add(f'<path d="M0 1H1200" stroke="{s.c["ln"]}" stroke-width="2"/>')
    for x, big, a, b in ((2, "1st", "of 140+ teams", "JIS Ideajam 2025"),
                         (600, "Top 10", "TechStorm Hackathon", "organised by IIM Calcutta")):
        s.text(big, x - 6, 140, 128, s.c["ac"], True, track=-0.05)
        s.text(a, x, 190, 28, s.c["fg"], True)
        s.text(b, x, 226, 26, s.c["mu"])
    s.save(path)


def draw_plate(theme, path, label, value):
    s = Svg(590, 112, f"{label}: {value}", theme)
    s.add(f'<path d="M3 56L19 4H571L587 56L571 108H19Z" fill="none" stroke="{s.c["ln"]}" stroke-width="2.5"/>')
    s.text(label, 44, 67, 32, s.c["fg"], True)
    s.text(value, 546, 66, 26, s.c["ac"], anchor="end")
    s.save(path)


def draw_pinout(repos, theme, path):
    groups = {}
    for r in repos:
        groups.setdefault(r["language"] or "Other", []).append(r)
    order = sorted(groups.items(), key=lambda g: (g[0] == "Other", -len(g[1]), g[0]))
    sides = ([], [])
    size = lambda side: sum(len(g[1]) + 1.7 for g in side)
    for g in order:
        sides[size(sides[1]) < size(sides[0])].append(g)

    row, x0, x1, top = 39, 450, 750, 26
    h = int(max(map(size, sides)) * row) + top + 34
    newest = repos[0]["name"]
    css = (".p{animation:p 2.6s ease-out infinite;transform-box:fill-box;transform-origin:center}"
           "@keyframes p{from{transform:scale(.7);opacity:.9}to{transform:scale(2.3);opacity:0}}"
           ".f{stroke-dasharray:5 7;animation:f 1.6s linear infinite}@keyframes f{to{stroke-dashoffset:-24}}")
    s = Svg(1200, h, f"Chip pinout: {len(repos)} repositories, one pin each, grouped by language", theme, css)
    s.add(f'<rect x="{x0}" y="3" width="{x1 - x0}" height="{h - 6}" rx="16" fill="{INK}" stroke="#5a4670" stroke-width="2.5"/>'
          f'<path d="M572 4a28 28 0 0 0 56 0" fill="{s.c["ln"]}"/>')
    cy, half = h / 2, 54
    # Real chips count pins down the left side and back up the right.
    for right, side in enumerate(sides):
        d = 1 if right else -1
        edge = x1 if right else x0
        anchor = "start" if right else "end"
        label = edge + d * 40
        slack = max(map(size, sides)) - size(side)
        y, pin = top + slack * row / 2, (len(repos) if right else 1)
        wires = []
        for gi, (lang, items) in enumerate(side):
            col, inner = lang_colour(lang, theme), lang_colour(lang, "dark")
            y += row
            s.text(f"{lang} · {len(items)}", label, y - 6, 28, col, True, anchor)
            ys = []
            for r in items:
                y += row
                py = y - 14
                ys.append(py)
                hot = r["name"] == newest
                s.add(f'<rect x="{edge if right else edge - 28}" y="{py - 6}" width="28" height="12" rx="2" fill="{col}"/>')
                s.text(str(pin), edge - d * 12, py + 6, 17, "#b9aed0", anchor="end" if right else "start")
                pin += -1 if right else 1
                stars = f'★{r["stargazers_count"]}' if r["stargazers_count"] else ""
                name = cut(r["name"], 26 - 4 * bool(stars) - 2 * hot)
                w = s.text(name, label, py + 8, 25, s.c["ac"] if hot else s.c["fg"], hot, anchor)
                if stars:
                    s.text(stars, label + d * (w + 12), py + 7, 20, s.c["mu"], anchor=anchor)
                if hot:
                    cx = label + d * (w + (70 if stars else 22))
                    s.add(f'<circle class="p" cx="{cx:.0f}" cy="{py}" r="7" fill="{s.c["ok"]}"/><circle cx="{cx:.0f}" cy="{py}" r="6" fill="{s.c["ok"]}"/>')
            bus, a, b = edge - d * 56, ys[0], ys[-1]
            stubs = "".join(f"M{edge - d * 42} {v}H{bus}" for v in ys)
            s.add(f'<path d="{stubs}M{bus} {a}V{b}" fill="none" stroke="{inner}" stroke-width="2.5" stroke-linecap="round"/>')
            dy = cy - half + 2 * half * (gi + 1) / (len(side) + 1)
            wires.append(((a + b) / 2, dy, inner))
            y += row * .7
        # One lane per group; the longest run sits nearest the die, so none cross.
        wires.sort(key=lambda w: abs(w[0] - w[1]))
        for i, (start, dy, inner) in enumerate(wires):
            die = 600 + d * half
            lane = bus + (die - bus) * (i + 1) / (len(wires) + 1)
            s.add(f'<path class="f" d="M{bus} {start:.0f}H{lane:.1f}V{dy:.0f}H{die}" fill="none" stroke="{inner}" stroke-width="2.5"/>')
    s.add(f'<rect x="{600 - half}" y="{cy - half}" width="{2 * half}" height="{2 * half}" rx="8" fill="{LILAC}"/>')
    s.text("DKB", 600, cy + 8, 50, INK, True, "middle", -0.03)
    s.text(f"{len(repos)} pins", 600, cy + 36, 20, INK, anchor="middle")
    s.save(path)


def draw_card(r, theme, path):
    s = Svg(590, 270, r["name"], theme)
    s.add(f'<rect x="1.5" y="1.5" width="587" height="267" rx="18" fill="{s.c["card"]}" stroke="{s.c["ln"]}" stroke-width="2.5"/>')
    x, room = 32, 526
    # The repo's own name, sent down one wire.
    wire = [b for ch in r["name"][:12] for b in bits(ch)]
    s.add(f'<path d="{trace(wire, x, room / len(wire), 44, 26)}" fill="none" stroke="{s.c["ac"]}" stroke-width="2" opacity=".7"/>')
    name = clean(r["name"] if "." in r["name"] else re.sub(r"[-_]+", " ", r["name"]))
    for size in (56, 50, 44, 38, 34):
        lines = wrap(name, int(room / (size * .57)), 2)
        whole = not any(ln.endswith("…") for ln in lines)
        if whole and (len(lines) == 1 or size <= 44):
            break
    y = 60 + size
    for ln in lines:
        s.text(ln, x, y, size, s.c["fg"], True, track=-0.03)
        y += size * 1.1
    y += 32 - size * .7
    for ln in wrap(clean(r["description"] or ""), 40, 2 if len(lines) == 1 else 1):
        s.text(ln, x, y, 22, s.c["mu"])
        y += 30
    lang = r["language"]
    if lang:
        s.add(f'<circle cx="{x + 8}" cy="236" r="8" fill="{lang_colour(lang, theme)}"/>')
        s.text(lang, x + 28, 244, 23, s.c["fg"])
    s.text(pushed(r), x + room, 244, 22, s.c["mu"], anchor="end")
    s.save(path)


def draw_activity(total, weeks, theme, path):
    s = Svg(1200, 290, f"{total} contributions in the last year, week by week", theme)
    w, top, base, peak = 800, 20, 220, max(max(weeks), 1)
    grid = "".join(f"M{w * i / 13:.1f} {top}V{base}" for i in range(14)) + "".join(f"M0 {top + 50 * i}H{w}" for i in range(5))
    s.add(f'<path d="{grid}" stroke="{s.c["ln"]}" stroke-width="1.2" opacity=".7"/>')
    d = trace([v / peak for v in weeks], 0, w / len(weeks), base, top + 34)
    s.add(f'<path d="{d}V{base}H0Z" fill="{s.c["ok"]}" opacity=".16"/><path d="{d}" fill="none" stroke="{s.c["ok"]}" stroke-width="3.5" stroke-linejoin="round"/>')
    px = min(max((weeks.index(peak) + .5) * w / len(weeks), 12), w - 12) if peak in weeks else 12
    s.text(str(peak), px, top + 26, 22, s.c["fg"], True, "middle")
    s.text("a year ago", 0, 256, 22, s.c["mu"])
    s.text("this week", w, 256, 22, s.c["mu"], anchor="end")
    s.text(str(total), 850, 138, 128, s.c["ac"], True, track=-0.05)
    s.text("contributions", 856, 188, 28, s.c["fg"], True)
    s.text("in the last year", 856, 224, 26, s.c["mu"])
    s.save(path)


# ------------------------------------------------------------------- data

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "profile-readme"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read().decode("utf-8")


def fetch_repos():
    repos, page = [], 1
    while True:
        batch = json.loads(get(f"https://api.github.com/users/{USER}/repos?per_page=100&page={page}"))
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    repos = [r for r in repos if not r["fork"] and not r["private"] and r["name"] not in HIDDEN]
    if not repos:
        raise SystemExit("GitHub returned no repositories, keeping the current README.")
    return sorted(repos, key=lambda r: r["pushed_at"] or r["created_at"], reverse=True)


def fetch_activity():
    page = get(f"https://github.com/users/{USER}/contributions")
    days = dict(re.findall(r'data-date="([\d-]+)" id="([\w-]+)"', page))
    tips = {i: int(n.replace(",", "")) for i, n in re.findall(r'<tool-tip[^>]*? for="([\w-]+)"[^>]*>\s*([\d,]+) contribution', page)}
    if len(days) < 300:
        raise ValueError("contribution calendar not recognised")
    first = min(map(dt.date.fromisoformat, days))
    last = max(map(dt.date.fromisoformat, days))
    weeks = [0] * ((last - first).days // 7 + 1)
    for day, cell in days.items():
        weeks[(dt.date.fromisoformat(day) - first).days // 7] += tips.get(cell, 0)
    return sum(weeks), weeks


def pushed(r):
    d = dt.date.fromisoformat((r["pushed_at"] or r["created_at"])[:10])
    return f"{d.day} {d:%b %Y}"


# ----------------------------------------------------------------- readme

def picture(name, alt, width="100%"):
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="assets/{name}-dark.svg">'
            f'<img src="assets/{name}-light.svg" width="{width}" alt="{html.escape(alt)}"></picture>')


def readme_latest(latest):
    cards = []
    for r in latest:
        about = f': {r["description"]}' if r["description"] else ""
        cards.append(f'<a href="{r["html_url"]}">{picture("auto/card-" + r["name"], r["name"] + about, "49%")}</a>')
    return "<p>\n" + "\n".join(cards) + "\n</p>"


def readme_all(repos):
    out = ["<details>", f"<summary><b>Open all {len(repos)} repositories as links</b></summary>", "<br>", "",
           "| Repository | Language | Last push |", "|:--|:--|:--|"]
    for r in repos:
        out.append(f'| [{r["name"]}]({r["html_url"]}) | {r["language"] or ""} | {pushed(r)} |')
    return "\n".join(out + ["", "</details>"])


def fill(text, key, block):
    a, b = f"<!-- {key}:start -->", f"<!-- {key}:end -->"
    if a not in text or b not in text:
        raise SystemExit(f"README.md is missing the {key} markers.")
    head, rest = text.split(a, 1)
    return f"{head}{a}\n{block}\n{b}{rest.split(b, 1)[1]}"


def main():
    # Everything that can fail on the network happens before the first write.
    repos = fetch_repos()
    try:
        activity = fetch_activity()
    except Exception as e:
        print(f"::warning::Activity chart left as it was: {e}")
        activity = None
    latest = [r for r in repos if r["name"] not in FEATURED][:LATEST]

    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    text = fill(text, "latest", readme_latest(latest))
    text = fill(text, "all", readme_all(repos))

    AUTO.mkdir(parents=True, exist_ok=True)
    keep = set()
    for theme in THEMES:
        draw_roles(theme, ASSETS / f"roles-{theme}.svg")
        draw_results(theme, ASSETS / f"results-{theme}.svg")
        draw_plate(theme, ASSETS / f"website-{theme}.svg", "Website", "debkumar-baksi")
        draw_pinout(repos, theme, AUTO / f"pinout-{theme}.svg")
        if activity:
            draw_activity(*activity, theme, AUTO / f"activity-{theme}.svg")
        for r in latest:
            name = f'card-{r["name"]}-{theme}.svg'
            draw_card(r, theme, AUTO / name)
            keep.add(name)
    for old in AUTO.glob("card-*.svg"):
        if old.name not in keep:
            old.unlink()
    readme.write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(repos)} repositories, latest: {', '.join(r['name'] for r in latest)}")


if __name__ == "__main__":
    main()
