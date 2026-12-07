#!/usr/bin/env python3
"""Generate continuously animated pixel-art profile SVGs from GitHub's public API."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import io
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

try:
    from PIL import Image
except ImportError:  # pragma: no cover - optional fallback when Pillow is absent
    Image = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOGIN = "govindupadhyay13"
API = "https://api.github.com"
BIO_LINE_1 = (
    "Software Engineering @ DTU building in AI/ML, computer vision, "
    "earth observation,"
)
BIO_LINE_2 = (
    "LLMs, RAG, and end-to-end AI systems. Co-author of Trust.EO (ICMLDE 2026)."
)
LANGUAGE_COLORS = {
    "C": "#555555",
    "C++": "#f34b7d",
    "CSS": "#563d7c",
    "HTML": "#e34c26",
    "JavaScript": "#f1e05a",
    "Python": "#3572a5",
    "TypeScript": "#3178c6",
}


def api_json(url: str, token: str, payload: dict | None = None):
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "pixel-profile-readme",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"GitHub API request failed for {url}: {exc}") from exc


def fetch_weather():
    query = urllib.parse.urlencode(
        {
            "latitude": "28.6139",
            "longitude": "77.2090",
            "current": "temperature_2m,weather_code,is_day",
            "timezone": "Asia/Kolkata",
        }
    )
    request = urllib.request.Request(
        f"https://api.open-meteo.com/v1/forecast?{query}",
        headers={"User-Agent": "pixel-profile-readme"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Delhi weather API request failed: {exc}") from exc

    current = data.get("current")
    if not current:
        raise RuntimeError("Delhi weather response did not contain current conditions.")
    conditions = {
        0: "CLEAR",
        1: "MOSTLY CLEAR",
        2: "PARTLY CLOUDY",
        3: "OVERCAST",
        45: "FOG",
        48: "FOG",
        51: "DRIZZLE",
        53: "DRIZZLE",
        55: "DRIZZLE",
        61: "RAIN",
        63: "RAIN",
        65: "HEAVY RAIN",
        71: "SNOW",
        73: "SNOW",
        75: "SNOW",
        80: "SHOWERS",
        81: "SHOWERS",
        82: "HEAVY SHOWERS",
        95: "THUNDERSTORM",
        96: "THUNDERSTORM",
        99: "THUNDERSTORM",
    }
    code = int(current.get("weather_code", 0))
    condition = conditions.get(code, "CURRENT WEATHER")
    is_day = bool(current.get("is_day", 1))
    return condition, f"{round(float(current['temperature_2m']))}°C", code, is_day


def fetch_profile(token: str, start: str, end: str):
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        login name location avatarUrl followers { totalCount }
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions totalPullRequestContributions
          contributionCalendar {
            totalContributions
            weeks { contributionDays { contributionCount date } }
          }
        }
      }
    }
    """
    result = api_json(
        "https://api.github.com/graphql",
        token,
        {"query": query, "variables": {"login": LOGIN, "from": start, "to": end}},
    )
    if result.get("errors"):
        messages = "; ".join(
            error.get("message", "Unknown GraphQL error") for error in result["errors"]
        )
        raise RuntimeError(f"GitHub GraphQL query failed: {messages}")
    profile = result.get("data", {}).get("user")
    if not profile or profile.get("login", "").lower() != LOGIN:
        raise RuntimeError(f"GitHub API did not return the expected profile {LOGIN}.")
    return profile


def fetch_public_repositories(token: str):
    repos = []
    page = 1
    while True:
        url = (
            f"{API}/users/{LOGIN}/repos?type=owner&sort=updated&per_page=100&page={page}"
        )
        batch = api_json(url, token)
        repos.extend(repo for repo in batch if not repo.get("fork"))
        if len(batch) < 100:
            return repos
        page += 1


def fetch_latest_commits(token: str, repos: list):
    commits = []
    recent_repos = sorted(
        repos, key=lambda repo: repo.get("updated_at", ""), reverse=True
    )[:8]
    for repo in recent_repos:
        url = f"{API}/repos/{repo['full_name']}/commits?per_page=5"
        for item in api_json(url, token):
            author = item.get("author") or {}
            if author.get("login", "").lower() != LOGIN:
                continue
            details = item.get("commit", {})
            commit_date = (
                details.get("committer") or details.get("author") or {}
            ).get("date", "")
            if commit_date:
                commits.append(
                    (commit_date, repo["name"], details.get("message", "Commit"))
                )
    commits.sort(key=lambda item: item[0], reverse=True)
    return commits[:6]


def fetch_avatar_pixels(avatar_url: str | None, grid_size: int):
    """Fetch GitHub avatar and downsample into an RGB grid."""
    if Image is None or not avatar_url:
        return None
    sep = "&" if "?" in avatar_url else "?"
    url = f"{avatar_url}{sep}s=128"
    request = urllib.request.Request(url, headers={"User-Agent": "pixel-profile-readme"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
        with Image.open(io.BytesIO(raw)) as img:
            rgb = img.convert("RGB").resize(
                (grid_size, grid_size), Image.Resampling.BILINEAR
            )
            pixels = []
            for y in range(grid_size):
                row = []
                for x in range(grid_size):
                    row.append(rgb.getpixel((x, y)))
                pixels.append(row)
            return pixels
    except Exception:
        return None


def escape(value) -> str:
    return html.escape(str(value), quote=True)


def shorten(value: str, limit: int) -> str:
    value = " ".join((value or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def streaks(calendar: dict, year: int):
    days = sorted(
        (dt.date.fromisoformat(day["date"]), int(day["contributionCount"]))
        for week in calendar.get("weeks", [])
        for day in week.get("contributionDays", [])
        if dt.date.fromisoformat(day["date"]).year == year
    )
    active = {date for date, count in days if count}
    best = run = 0
    previous = None
    for date, count in days:
        if count:
            run = run + 1 if previous and date == previous + dt.timedelta(days=1) else 1
            best = max(best, run)
            previous = date
        else:
            run = 0
            previous = None
    today = dt.date.today()
    cursor = today if today in active else today - dt.timedelta(days=1)
    current = 0
    while cursor in active:
        current += 1
        cursor -= dt.timedelta(days=1)
    return current, best


def svg_scene(
    profile: dict,
    weather: tuple[str, str, int, bool],
    languages: list[str],
    commits: list,
):
    condition, temperature, weather_code, is_day = weather
    name = escape((profile.get("name") or profile["login"]).upper())
    now_ist = dt.datetime.now(ZoneInfo("Asia/Kolkata"))
    clock = now_ist.strftime("%H:%M")
    hour_angle = (now_ist.hour % 12) * 30 + now_ist.minute * 0.5
    minute_angle = now_ist.minute * 6

    book_colors = ["#4c91c8", "#ecc84b", "#e36c4f", "#8465b1", "#48b884"]
    books = []
    for index, language in enumerate(languages[:4]):
        x = 678 + index * 29
        color = book_colors[index % len(book_colors)]
        label = escape(shorten(language or "CODE", 7).upper())
        books.append(
            f'<rect x="{x}" y="102" width="23" height="45" rx="2" fill="{color}"/>'
            f'<rect x="{x + 4}" y="107" width="15" height="3" fill="#ffffff" opacity=".28"/>'
            f'<rect x="{x + 4}" y="113" width="10" height="2" fill="#ffffff" opacity=".18"/>'
            f'<text x="{x + 11.5}" y="140" text-anchor="middle" fill="#101722" font-family="monospace" font-size="5" font-weight="bold">{label}</text>'
        )

    # Scrolling terminal commit lines (duplicated for seamless infinite loop)
    commit_lines = []
    if commits:
        for _, repo, message in commits[:6]:
            commit_lines.append(escape(shorten(f"{repo}: {message}", 41)))
    else:
        commit_lines = [
            "Govindupadhyay13: live studio initialized",
            "FinGuard.io: fix(disease-detection): add ViT",
            "TalkIt: feat: voice copilot pipeline",
            "Trust.EO: docs: ICMLDE 2026 camera-ready",
        ]
    while len(commit_lines) < 5:
        commit_lines.extend(commit_lines[: 5 - len(commit_lines)])
    line_h = 20
    loop_h = len(commit_lines) * line_h
    scrolling_rows = []
    for dup in range(2):
        for idx, text_line in enumerate(commit_lines):
            y = 122 + (dup * len(commit_lines) + idx) * line_h
            prefix_color = "#70e293" if idx % 2 == 0 else "#56c785"
            scrolling_rows.append(
                f'<text x="328" y="{y}" fill="{prefix_color}" font-family="monospace" font-size="9.5">'
                f'<tspan fill="#3fa364">$ </tspan>{text_line}</text>'
            )

    # Weather sky & animated particles
    sky_colors = (
        ("#6ab5ed", "#7cc4f5", "#70bcf1", "#65b0e8")
        if is_day
        else ("#111c33", "#15223d", "#131f38", "#0f192e")
    )
    celestial = (
        '<circle cx="185" cy="92" r="14" fill="#ffd64c" class="sun-pulse"/>'
        '<circle cx="185" cy="92" r="20" fill="#ffd64c" opacity=".18" class="sun-halo"/>'
        if is_day
        else '<circle cx="185" cy="92" r="12" fill="#f3e9b8"/><circle cx="190" cy="89" r="10" fill="#15223d"/>'
        '<rect x="76" y="78" width="3" height="3" fill="#fff8d6" class="twinkle-a"/>'
        '<rect x="115" y="96" width="3" height="3" fill="#fff8d6" class="twinkle-b"/>'
        '<rect x="158" y="146" width="3" height="3" fill="#fff8d6" class="twinkle-a"/>'
    )
    rain_layer = ""
    if weather_code in (51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99):
        drops = []
        for idx, rx in enumerate([72, 92, 114, 152, 174, 198, 210]):
            delay = (idx * 0.23) % 1.4
            drops.append(
                f'<rect x="{rx}" y="70" width="2" height="10" fill="#b7e2ff" opacity=".75">'
                f'<animate attributeName="y" values="60;185" dur="1.1s" begin="{delay:.2f}s" repeatCount="indefinite"/>'
                f"</rect>"
            )
        rain_layer = "".join(drops)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 370" role="img" aria-labelledby="title desc" shape-rendering="crispEdges">
<title id="title">{name} pixel studio</title>
<desc id="desc">Continuously animated pixel-art studio with live GitHub commits, Delhi weather, clock, and language bookshelf.</desc>
<defs>
  <linearGradient id="wall" x2="0" y2="1">
    <stop stop-color="#151c29"/>
    <stop offset="1" stop-color="#1f2738"/>
  </linearGradient>
  <pattern id="brick" width="44" height="34" patternUnits="userSpaceOnUse">
    <path d="M0 33H44M22 0V17M0 17H44M0 0V17" fill="none" stroke="#283144" stroke-width="2"/>
  </pattern>
  <clipPath id="winClip">
    <rect x="60" y="65" width="160" height="118"/>
  </clipPath>
  <clipPath id="termClip">
    <rect x="316" y="109" width="298" height="116"/>
  </clipPath>
</defs>
<style>
  @keyframes scrollCommits {{
    0% {{ transform: translateY(0px); }}
    100% {{ transform: translateY(-{loop_h}px); }}
  }}
  @keyframes cloudDrift {{
    0% {{ transform: translateX(-60px); }}
    100% {{ transform: translateX(185px); }}
  }}
  @keyframes cloudDriftSlow {{
    0% {{ transform: translateX(-80px); }}
    100% {{ transform: translateX(190px); }}
  }}
  @keyframes steamRise {{
    0% {{ transform: translateY(0px); opacity: 0; }}
    25% {{ opacity: .75; }}
    100% {{ transform: translateY(-22px); opacity: 0; }}
  }}
  @keyframes zFloat {{
    0% {{ transform: translate(0px, 0px); opacity: 0; }}
    25% {{ opacity: .9; }}
    100% {{ transform: translate(10px, -22px); opacity: 0; }}
  }}
  @keyframes catBreathe {{
    0%, 100% {{ transform: scaleY(1); }}
    50% {{ transform: scaleY(1.06); }}
  }}
  @keyframes lampGlow {{
    0%, 100% {{ opacity: .18; }}
    50% {{ opacity: .30; }}
  }}
  @keyframes blinkCursor {{
    0%, 49% {{ opacity: 1; }}
    50%, 100% {{ opacity: 0; }}
  }}
  @keyframes plantSway {{
    0%, 100% {{ transform: rotate(-2deg); }}
    50% {{ transform: rotate(2.5deg); }}
  }}
  @keyframes pulseSun {{
    0%, 100% {{ opacity: .16; }}
    50% {{ opacity: .34; }}
  }}
  @keyframes twinkle {{
    0%, 100% {{ opacity: .2; }}
    50% {{ opacity: 1; }}
  }}
  .commits-track {{ animation: scrollCommits 14s linear infinite; }}
  .cloud-a {{ animation: cloudDrift 18s linear infinite; }}
  .cloud-b {{ animation: cloudDriftSlow 26s linear infinite; animation-delay: -11s; }}
  .steam-1 {{ animation: steamRise 2.6s ease-out infinite; }}
  .steam-2 {{ animation: steamRise 2.6s ease-out infinite; animation-delay: 1.3s; }}
  .z-1 {{ animation: zFloat 2.8s ease-out infinite; }}
  .z-2 {{ animation: zFloat 2.8s ease-out infinite; animation-delay: 1.4s; }}
  .cat-body {{ transform-box: fill-box; transform-origin: center bottom; animation: catBreathe 3.4s ease-in-out infinite; }}
  .lamp-cone {{ animation: lampGlow 4s ease-in-out infinite; }}
  .cursor {{ animation: blinkCursor 1s steps(1) infinite; }}
  .plant {{ transform-box: fill-box; transform-origin: center bottom; animation: plantSway 4.8s ease-in-out infinite; }}
  .sun-halo {{ animation: pulseSun 3.5s ease-in-out infinite; }}
  .twinkle-a {{ animation: twinkle 2.4s ease-in-out infinite; }}
  .twinkle-b {{ animation: twinkle 3.1s ease-in-out infinite; animation-delay: 1s; }}
</style>

<!-- Wall -->
<rect width="846" height="370" rx="16" fill="url(#wall)"/>
<rect width="846" height="292" rx="16" fill="url(#brick)" opacity=".36"/>

<!-- Nameplate -->
<rect x="245" y="15" width="358" height="43" fill="#efe2c7" stroke="#0e1219" stroke-width="6"/>
<text x="424" y="44" text-anchor="middle" fill="#1e1b1a" font-family="monospace" font-size="22" font-weight="bold" letter-spacing="1">{name}</text>

<!-- Window -->
<rect x="48" y="53" width="184" height="142" fill="#222b3c" stroke="#0c121d" stroke-width="9"/>
<g clip-path="url(#winClip)">
  <rect x="60" y="65" width="80" height="60" fill="{sky_colors[0]}"/>
  <rect x="140" y="65" width="80" height="60" fill="{sky_colors[1]}"/>
  <rect x="60" y="125" width="80" height="58" fill="{sky_colors[2]}"/>
  <rect x="140" y="125" width="80" height="58" fill="{sky_colors[3]}"/>
  {celestial}
  <g class="cloud-a">
    <path d="M68 82h28v8H68zM74 76h16v6H74z" fill="#f3f7fb" opacity=".92"/>
  </g>
  <g class="cloud-b">
    <path d="M90 144h34v8H90zM98 138h18v6H98z" fill="#eef4fa" opacity=".78"/>
  </g>
  {rain_layer}
</g>
<!-- Window Mullions -->
<rect x="136" y="61" width="8" height="126" fill="#222b3c"/>
<rect x="56" y="123" width="168" height="8" fill="#222b3c"/>
<rect x="46" y="196" width="190" height="10" fill="#64432f"/>
<text x="141" y="221" text-anchor="middle" fill="#b9c3d2" font-family="monospace" font-size="8.5" letter-spacing="1">{escape(condition)} · {escape(temperature)} · DELHI</text>

<!-- Wall Clock -->
<circle cx="789" cy="50" r="25" fill="#e7dfc9" stroke="#0e1219" stroke-width="5"/>
<circle cx="789" cy="50" r="2" fill="#252633"/>
<line x1="789" y1="50" x2="789" y2="38" stroke="#252633" stroke-width="3.5" transform="rotate({hour_angle:.1f} 789 50)"/>
<line x1="789" y1="50" x2="789" y2="31" stroke="#252633" stroke-width="2.5" transform="rotate({minute_angle:.1f} 789 50)"/>
<line x1="789" y1="50" x2="789" y2="30" stroke="#c94f4f" stroke-width="1.5">
  <animateTransform attributeName="transform" type="rotate" from="0 789 50" to="360 789 50" dur="60s" repeatCount="indefinite"/>
</line>
<text x="789" y="88" text-anchor="middle" fill="#bdc5d0" font-family="monospace" font-size="9">{clock} IST</text>

<!-- Bookshelves -->
<rect x="665" y="151" width="157" height="9" fill="#60422f"/>
{''.join(books)}
<rect x="674" y="151" width="145" height="8" fill="#765137"/>
<rect x="665" y="212" width="157" height="8" fill="#60422f"/>
<rect x="692" y="194" width="18" height="18" fill="#3a4c63"/>
<rect x="720" y="186" width="12" height="26" fill="#d9a441"/>
<rect x="748" y="198" width="24" height="14" fill="#4f6d7a"/>

<!-- Desk Lamp & Ambient Glow -->
<polygon points="274,142 325,142 355,255 245,255" fill="#ffd970" class="lamp-cone"/>
<rect x="284" y="114" width="32" height="26" fill="#ecc84b" stroke="#0f151f" stroke-width="3"/>
<rect x="296" y="140" width="6" height="115" fill="#394352"/>
<rect x="282" y="249" width="34" height="6" fill="#2a323e"/>

<!-- Monitor -->
<rect x="300" y="75" width="330" height="170" fill="#333d4b" stroke="#111823" stroke-width="9"/>
<rect x="313" y="88" width="304" height="142" fill="#07100f"/>
<rect x="313" y="88" width="304" height="142" fill="#0b2117" opacity=".45"/>
<text x="328" y="103" fill="#70e293" font-family="monospace" font-size="9" font-weight="bold">GITHUB / RECENT COMMITS</text>
<line x1="324" y1="108" x2="604" y2="108" stroke="#183a28" stroke-width="1"/>
<g clip-path="url(#termClip)">
  <g class="commits-track">
    {''.join(scrolling_rows)}
  </g>
</g>
<rect x="328" y="216" width="6" height="10" fill="#70e293" class="cursor"/>
<rect x="420" y="245" width="85" height="14" fill="#313b49"/>

<!-- Desk -->
<rect x="263" y="255" width="382" height="17" fill="#68452f"/>
<rect x="272" y="272" width="12" height="56" fill="#523927"/>
<rect x="624" y="272" width="12" height="56" fill="#523927"/>
<rect x="244" y="328" width="420" height="12" fill="#3c2c25"/>

<!-- Office Chair -->
<rect x="435" y="266" width="54" height="46" rx="4" fill="#28313e"/>
<rect x="456" y="312" width="12" height="22" fill="#1b212b"/>
<rect x="438" y="332" width="48" height="6" fill="#1b212b"/>

<!-- Coffee Mug & Rising Steam -->
<rect x="576" y="232" width="22" height="23" rx="2" fill="#e6dfd3"/>
<rect x="598" y="238" width="7" height="11" fill="none" stroke="#e6dfd3" stroke-width="3"/>
<rect x="581" y="221" width="4" height="7" fill="#cbd5e1" class="steam-1"/>
<rect x="589" y="219" width="4" height="7" fill="#cbd5e1" class="steam-2"/>

<!-- Potted Plant -->
<rect x="190" y="294" width="42" height="36" fill="#965a3b"/>
<rect x="186" y="288" width="50" height="8" fill="#78462d"/>
<g class="plant">
  <path d="M211 288v-42m0 14-17-10m17 2 17-11m-17 0v-12m0 26 18 2m-18 7-16 5" fill="none" stroke="#39a65c" stroke-width="7"/>
</g>

<!-- Sleeping Cat -->
<g class="cat-body">
  <rect x="682" y="311" width="73" height="22" rx="10" fill="#e7a24f"/>
  <rect x="704" y="298" width="43" height="20" rx="8" fill="#f0ad5d"/>
  <rect x="704" y="293" width="12" height="13" fill="#f0ad5d"/>
  <rect x="735" y="293" width="12" height="13" fill="#f0ad5d"/>
  <rect x="711" y="303" width="5" height="2" fill="#382a26"/>
  <rect x="731" y="303" width="5" height="2" fill="#382a26"/>
  <path d="M682 319h-15v8h15m71-9h12v8h-12" fill="none" stroke="#f0ad5d" stroke-width="7"/>
</g>
<text x="756" y="286" fill="#9ba6b8" font-family="monospace" font-size="14" font-weight="bold" class="z-1">Z</text>
<text x="770" y="274" fill="#9ba6b8" font-family="monospace" font-size="11" font-weight="bold" class="z-2">z</text>

<!-- Floor -->
<rect y="340" width="846" height="30" fill="#171a20"/>
<rect y="340" width="846" height="7" fill="#64432f"/>
<path d="M14 356h250m18 0h150m20 0h310" stroke="#2d2928" stroke-width="4"/>
<text x="826" y="362" text-anchor="end" fill="#5e697a" font-family="monospace" font-size="8">PIXEL STUDIO · LIVE</text>
</svg>'''


def svg_living_identity(
    profile: dict,
    repos: list,
    stats: dict,
    languages: list[str],
    avatar_grid: list | None,
):
    full_name = profile.get("name") or "Govind Upadhyay"
    parts = full_name.split(maxsplit=1)
    first_name = escape(parts[0])
    last_name = escape(parts[1] if len(parts) > 1 else "")
    location = escape(profile.get("location") or "Delhi")
    lang_line = escape(" / ".join(languages[:3]) if languages else "Python / TypeScript / AI")

    # Halftone dot-matrix portrait inside right orbital circle (center 655, 175)
    dots = []
    grid_n = 34
    cell = 6.2
    start_x = 655 - (grid_n * cell) / 2
    start_y = 175 - (grid_n * cell) / 2
    for row in range(grid_n):
        for col in range(grid_n):
            cx = start_x + col * cell + cell / 2
            cy = start_y + row * cell + cell / 2
            dist = ((cx - 655) ** 2 + (cy - 175) ** 2) ** 0.5
            if dist > 112:
                continue
            if avatar_grid and row < len(avatar_grid) and col < len(avatar_grid[row]):
                r, g, b = avatar_grid[row][col]
                lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
                radius = 0.7 + lum * 1.9
                opacity = 0.18 + lum * 0.75
                fill = f"#{r:02x}{g:02x}{b:02x}" if lum > 0.35 else "#6b84a6"
            else:
                # Crisp stylized fallback silhouette
                dx = (col - grid_n / 2) / (grid_n / 2)
                dy = (row - grid_n / 2) / (grid_n / 2)
                head = (dx * 1.35) ** 2 + ((dy + 0.22) * 1.25) ** 2 < 0.28
                shoulders = (dx * 0.85) ** 2 + ((dy - 0.85) * 1.1) ** 2 < 0.55
                lum = 0.82 if (head or shoulders) else 0.18
                radius = 1.0 + lum * 1.6
                opacity = 0.22 + lum * 0.68
                fill = "#b8cce6" if lum > 0.5 else "#32445c"
            dots.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius:.2f}" fill="{fill}" opacity="{opacity:.2f}"/>'
            )

    metrics = [
        ("REPOSITORIES", len(repos)),
        ("STARS", stats["stars"]),
        ("CONTRIBUTIONS", stats["contributions"]),
        ("FOLLOWERS", stats["followers"]),
    ]
    stat_nodes = []
    for idx, (label, val) in enumerate(metrics):
        x = 46 + idx * 195
        stat_nodes.append(
            f'<text x="{x}" y="346" fill="#7c8a9e" font-family="monospace" font-size="9.5" letter-spacing="1.5">{label}</text>'
            f'<text x="{x}" y="378" fill="#eef3fa" font-family="monospace" font-size="25" font-weight="bold">{val}</text>'
        )
        if idx < len(metrics) - 1:
            stat_nodes.append(
                f'<circle cx="{x + 155}" cy="356" r="2.5" fill="#4d88ff" class="dot-pulse"/>'
            )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 410" role="img" aria-labelledby="title desc">
<title id="title">Living Identity - {escape(full_name)}</title>
<desc id="desc">Animated living identity card with rotating orbital radar, halftone portrait, and live GitHub metrics.</desc>
<defs>
  <pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse">
    <path d="M 24 0 L 0 0 0 24" fill="none" stroke="#152031" stroke-width="1"/>
  </pattern>
  <pattern id="dotFont" width="4" height="4" patternUnits="userSpaceOnUse">
    <rect x="0" y="0" width="2.5" height="2.5" fill="#e6edf7"/>
    <rect x="2.5" y="2.5" width="1.5" height="1.5" fill="#9fb8db" opacity=".5"/>
  </pattern>
  <linearGradient id="scanGrad" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#4d88ff" stop-opacity="0"/>
    <stop offset="50%" stop-color="#4d88ff" stop-opacity="0.16"/>
    <stop offset="100%" stop-color="#4d88ff" stop-opacity="0"/>
  </linearGradient>
</defs>
<style>
  @keyframes scanSweep {{
    0% {{ transform: translateY(-60px); }}
    100% {{ transform: translateY(420px); }}
  }}
  @keyframes pulseDot {{
    0%, 100% {{ opacity: .35; transform: scale(0.9); }}
    50% {{ opacity: 1; transform: scale(1.25); }}
  }}
  @keyframes blink {{
    0%, 49% {{ opacity: 1; }}
    50%, 100% {{ opacity: 0; }}
  }}
  .scanline {{ animation: scanSweep 7s linear infinite; }}
  .dot-pulse {{ transform-box: fill-box; transform-origin: center; animation: pulseDot 2.4s ease-in-out infinite; }}
  .cursor {{ animation: blink 1s steps(1) infinite; }}
</style>

<rect width="846" height="410" rx="16" fill="#0a0f18" stroke="#1d283a"/>
<rect width="846" height="410" rx="16" fill="url(#grid)" opacity=".75"/>
<rect x="0" y="0" width="846" height="46" fill="url(#scanGrad)" class="scanline"/>

<!-- Top Header -->
<text x="46" y="38" fill="#6f8099" font-family="monospace" font-size="10" letter-spacing="2">CUSTOM STUDIO / LIVING IDENTITY</text>
<circle cx="672" cy="34" r="3.5" fill="#3fe070" class="dot-pulse"/>
<text x="684" y="38" fill="#8b9ab0" font-family="monospace" font-size="10">@{LOGIN}</text>

<!-- Hero Name -->
<text x="46" y="106" fill="#4d88ff" font-family="monospace" font-size="11" letter-spacing="2.2">HELLO, WORLD. I&apos;M<tspan class="cursor"> _</tspan></text>
<text x="46" y="166" fill="url(#dotFont)" font-family="monospace" font-size="56" font-weight="bold" letter-spacing="2">{first_name}</text>
<text x="46" y="224" fill="url(#dotFont)" font-family="monospace" font-size="56" font-weight="bold" letter-spacing="2">{last_name}</text>
<text x="46" y="264" fill="#d5dfed" font-family="monospace" font-size="14">{lang_line}</text>
<text x="46" y="288" fill="#6e7f96" font-family="monospace" font-size="11">{location} · DTU</text>

<!-- Orbital Radar & Halftone Portrait -->
<g>
  <circle cx="655" cy="175" r="126" fill="none" stroke="#223554" stroke-width="1.2" stroke-dasharray="18 10 6 10">
    <animateTransform attributeName="transform" type="rotate" from="0 655 175" to="360 655 175" dur="28s" repeatCount="indefinite"/>
  </circle>
  <circle cx="655" cy="175" r="115" fill="none" stroke="#36598f" stroke-width="1" stroke-dasharray="40 24 8 24" opacity=".8">
    <animateTransform attributeName="transform" type="rotate" from="360 655 175" to="0 655 175" dur="20s" repeatCount="indefinite"/>
  </circle>
  {''.join(dots)}
</g>

<!-- Divider & Bottom Stats -->
<line x1="46" y1="318" x2="800" y2="318" stroke="#1e2a3d" stroke-width="1"/>
{''.join(stat_nodes)}
<text x="800" y="394" text-anchor="end" fill="#4b5a70" font-family="monospace" font-size="8.5">live github identity</text>
</svg>'''


def svg_profile(profile: dict, repos: list, stats: dict, year: int, avatar_grid: list | None):
    name = escape(profile.get("name") or profile["login"])
    location = escape(profile.get("location") or "Delhi")

    # Pixelated 16x16 avatar on right
    avatar_pixels = []
    px_size = 4
    ax0, ay0 = 748, 34
    for r_idx in range(16):
        for c_idx in range(16):
            if avatar_grid and r_idx < len(avatar_grid) and c_idx < len(avatar_grid[r_idx]):
                r, g, b = avatar_grid[r_idx][c_idx]
                fill = f"#{r:02x}{g:02x}{b:02x}"
            else:
                fill = "#4179a6" if (r_idx + c_idx) % 2 == 0 else "#2a3b52"
            avatar_pixels.append(
                f'<rect x="{ax0 + c_idx * px_size}" y="{ay0 + r_idx * px_size}" width="{px_size}" height="{px_size}" fill="{fill}"/>'
            )

    bar_metrics = [
        ("COMMITS", stats["commits"]),
        ("PULL REQS", stats["prs"]),
        ("STARS", stats["stars"]),
        ("BEST STREAK", f'{stats["best_streak"]}D'),
    ]
    bar_nodes = []
    for idx, (label, value) in enumerate(bar_metrics):
        x = 34 + idx * 198
        bar_nodes.append(
            f'<text x="{x}" y="220" fill="#eef2f8" font-family="monospace" font-size="25" font-weight="bold">{value}</text>'
            f'<text x="{x}" y="242" fill="#8993a4" font-family="monospace" font-size="10.5" letter-spacing="1.2">{label}</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 264" role="img" aria-labelledby="title" shape-rendering="crispEdges">
<title id="title">About {name} and live GitHub statistics</title>
<style>
  @keyframes blink {{
    0%, 49% {{ opacity: 1; }}
    50%, 100% {{ opacity: 0; }}
  }}
  @keyframes statusPulse {{
    0%, 100% {{ opacity: .5; }}
    50% {{ opacity: 1; }}
  }}
  .cursor {{ animation: blink 1s steps(1) infinite; }}
  .status-dot {{ animation: statusPulse 2s ease-in-out infinite; }}
</style>

<!-- ABOUT Card -->
<rect x="1" y="1" width="844" height="168" rx="14" fill="#131922" stroke="#242e3b"/>
<text x="30" y="34" fill="#42d36c" font-family="monospace" font-size="14" font-weight="bold">&gt; ABOUT<tspan class="cursor">_</tspan></text>
<text x="30" y="68" fill="#f2f5fa" font-family="Arial,sans-serif" font-size="23" font-weight="bold">{name}</text>
<text x="30" y="95" fill="#c1c8d3" font-family="Arial,sans-serif" font-size="13">{escape(BIO_LINE_1)}</text>
<text x="30" y="114" fill="#a7b0bd" font-family="Arial,sans-serif" font-size="12.5">{escape(BIO_LINE_2)}</text>
<text x="30" y="142" fill="#8791a0" font-family="monospace" font-size="10.5">{location} · {stats["followers"]} followers · {len(repos)} repositories · ★ {stats["stars"]} stars</text>

<!-- Pixelated Avatar -->
<rect x="744" y="30" width="72" height="72" fill="#1e2736" stroke="#dce4ec" stroke-width="3"/>
{''.join(avatar_pixels)}
<circle cx="814" cy="100" r="5" fill="#42d36c" stroke="#131922" stroke-width="2" class="status-dot"/>

<!-- Bottom 4-Stat Pixel Bar -->
<rect x="1" y="182" width="844" height="80" rx="14" fill="#131922" stroke="#242e3b"/>
{''.join(bar_nodes)}
</svg>'''


def svg_projects(repos: list):
    projects = sorted(
        (repo for repo in repos if repo["name"].lower() != LOGIN.lower()),
        key=lambda repo: (repo.get("stargazers_count", 0), repo.get("updated_at", "")),
        reverse=True,
    )[:4]
    cards = []
    for index, repo in enumerate(projects):
        x = 22 + (index % 2) * 411
        y = 55 + (index // 2) * 139
        color = LANGUAGE_COLORS.get(repo.get("language"), "#3683b6")
        seed = hashlib.sha256(repo["name"].encode()).digest()
        # Symmetric 6x6 retro pixel sprite
        pixels = []
        for row in range(6):
            for col in range(3):
                if (seed[(row * 3 + col) % len(seed)] >> ((row + col) % 5)) & 1:
                    for mirror_col in (col, 5 - col):
                        pixels.append(
                            f'<rect x="{x + 25 + mirror_col * 8}" y="{y + 23 + row * 8}" width="7" height="7" fill="{color}"/>'
                        )
        title = escape(shorten(repo["name"], 26))
        desc = shorten(repo.get("description") or "Open-source project in progress.", 74)
        language = escape(repo.get("language") or "Code")
        stars = int(repo.get("stargazers_count", 0))
        delay = f"{index * 0.45:.2f}s"
        cards.append(
            f'<rect x="{x}" y="{y}" width="397" height="126" rx="12" fill="#131922" stroke="#242e3b"/>'
            f'<rect x="{x + 15}" y="{y + 17}" width="78" height="78" rx="8" fill="{color}" opacity=".18"/>'
            f'<g class="sprite-float" style="animation-delay:{delay}">{"".join(pixels)}</g>'
            f'<text x="{x + 111}" y="{y + 35}" fill="#eef1f6" font-family="monospace" font-size="13" font-weight="bold">{title}</text>'
            f'<text x="{x + 111}" y="{y + 59}" fill="#9ba4b0" font-family="Arial,sans-serif" font-size="11">{escape(desc[:38])}</text>'
            f'<text x="{x + 111}" y="{y + 76}" fill="#9ba4b0" font-family="Arial,sans-serif" font-size="11">{escape(desc[38:])}</text>'
            f'<text x="{x + 112}" y="{y + 108}" fill="#42d36c" font-family="monospace" font-size="11">★ {stars}</text>'
            f'<rect x="{x + 290}" y="{y + 98}" width="12" height="12" rx="2" fill="{color}"/>'
            f'<text x="{x + 309}" y="{y + 108}" fill="#a9b1bc" font-family="Arial,sans-serif" font-size="10.5">{language}</text>'
        )
    if not cards:
        cards.append(
            '<text x="35" y="105" fill="#a9b1bc" font-family="monospace" font-size="14">No public projects found.</text>'
        )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 345" role="img" aria-labelledby="title" shape-rendering="crispEdges">
<title id="title">Live GitHub projects for {LOGIN}</title>
<style>
  @keyframes spriteFloat {{
    0%, 100% {{ transform: translateY(0px); }}
    50% {{ transform: translateY(-2.5px); }}
  }}
  .sprite-float {{ animation: spriteFloat 3.2s ease-in-out infinite; }}
</style>
<rect width="846" height="345" rx="15" fill="#0d1117"/>
<text x="22" y="34" fill="#42d36c" font-family="monospace" font-size="17" font-weight="bold">&gt; PROJECTS</text>
<path d="M150 28H820" stroke="#252c35" stroke-dasharray="4 5"/>
{''.join(cards)}
</svg>'''


def svg_activity(calendar: dict, stats: dict, year: int):
    weeks = calendar.get("weeks", [])[-52:]
    cell, gap, left, top = 8, 3, 30, 58
    shades = ["#1a222d", "#0c4428", "#116a37", "#1a9e50", "#3ed76f"]
    cells = []
    labels = []
    for week_index, week in enumerate(weeks):
        for day in week.get("contributionDays", []):
            date = dt.date.fromisoformat(day["date"])
            if date.year == year and date.day == 1:
                labels.append(
                    f'<text x="{left + week_index * (cell + gap)}" y="43" fill="#8993a1" font-family="monospace" font-size="8">{date.strftime("%b").upper()}</text>'
                )
            count = int(day["contributionCount"])
            level = 0 if count == 0 else min(4, 1 + count // 3)
            y = top + ((date.weekday() + 1) % 7) * (cell + gap)
            twinkle_cls = ""
            if level >= 3:
                phase = (week_index + date.weekday()) % 3
                twinkle_cls = f' class="cell-glow-{phase}"'
            cells.append(
                f'<rect x="{left + week_index * (cell + gap)}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{shades[level]}"{twinkle_cls}>'
                f"<title>{date.isoformat()}: {count} contributions</title></rect>"
            )
    current, best = stats["current_streak"], stats["best_streak"]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 238" role="img" aria-labelledby="title" shape-rendering="crispEdges">
<title id="title">GitHub contribution activity in {year}</title>
<style>
  @keyframes cellPulse {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: .55; }}
  }}
  .cell-glow-0 {{ animation: cellPulse 2.8s ease-in-out infinite; }}
  .cell-glow-1 {{ animation: cellPulse 2.8s ease-in-out infinite; animation-delay: .9s; }}
  .cell-glow-2 {{ animation: cellPulse 2.8s ease-in-out infinite; animation-delay: 1.8s; }}
</style>
<rect x="1" y="1" width="844" height="236" rx="15" fill="#131922" stroke="#242e3b"/>
<text x="28" y="35" fill="#42d36c" font-family="monospace" font-size="14" font-weight="bold">&gt; ACTIVITY</text>
<text x="30" y="54" fill="#8993a1" font-family="monospace" font-size="8">THIS YEAR</text>
{''.join(labels)}
{''.join(cells)}
<text x="675" y="68" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">CURRENT STREAK</text>
<text x="675" y="92" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="19" font-weight="bold">{current} day{"s" if current != 1 else ""}</text>
<text x="675" y="125" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">BEST STREAK · {year}</text>
<text x="675" y="149" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="19" font-weight="bold">{best} day{"s" if best != 1 else ""}</text>
<text x="675" y="181" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">THIS YEAR</text>
<text x="675" y="207" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="20" font-weight="bold">{calendar["totalContributions"]}</text>
</svg>'''


def sample_data():
    """Offline sample payload for local preview/verification without a GitHub token."""
    today = dt.date.today()
    weeks = []
    start = today - dt.timedelta(days=364)
    for w in range(52):
        days = []
        for d in range(7):
            date = start + dt.timedelta(days=w * 7 + d)
            count = ((w * 7 + d) * 13) % 7 if (w + d) % 3 == 0 else 0
            days.append({"date": date.isoformat(), "contributionCount": count})
        weeks.append({"contributionDays": days})
    profile = {
        "login": LOGIN,
        "name": "Govind Upadhyay",
        "location": "Delhi",
        "avatarUrl": f"https://avatars.githubusercontent.com/{LOGIN}",
        "followers": {"totalCount": 1},
        "contributionsCollection": {
            "totalCommitContributions": 221,
            "totalPullRequestContributions": 3,
            "contributionCalendar": {"totalContributions": 421, "weeks": weeks},
        },
    }
    repos = [
        {"name": "FinGuard.io", "description": "AI-powered aquaculture monitoring and fish disease detection platform.", "language": "TypeScript", "stargazers_count": 3, "updated_at": "2026-12-01T10:00:00Z"},
        {"name": "FilesFixed.io", "description": "Fast client-side file utility and conversion studio.", "language": "JavaScript", "stargazers_count": 2, "updated_at": "2026-11-28T10:00:00Z"},
        {"name": "Agentic_deep_reseacher", "description": "Agentic deep research system for autonomous exploration and synthesis.", "language": "Python", "stargazers_count": 2, "updated_at": "2026-11-20T10:00:00Z"},
        {"name": "Digital_Twin", "description": "RAG-based knowledge assistant with hybrid search and reranking.", "language": "Python", "stargazers_count": 1, "updated_at": "2026-11-15T10:00:00Z"},
    ]
    commits = [
        ("2026-12-07T09:00:00Z", "FinGuard.io", "fix(disease-detection): add ViT fallback"),
        ("2026-12-06T18:00:00Z", "TalkIt", "feat: add direct executor CI pipeline"),
        ("2026-12-05T14:00:00Z", "FinGuard.io", "feat(blue-economy): upgrade telemetry"),
        ("2026-12-04T11:00:00Z", "Govindupadhyay13", "feat: build animated pixel studio"),
        ("2026-12-03T16:00:00Z", "Digital_Twin", "perf: tune hybrid BM25 reranker"),
    ]
    return profile, repos, commits


def main():
    parser = argparse.ArgumentParser(description="Render animated pixel-art profile SVGs.")
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Render using local sample data (for testing without GITHUB_TOKEN).",
    )
    args = parser.parse_args()

    now = dt.datetime.now(dt.timezone.utc)
    year = now.year

    if args.sample:
        profile, repos, commits = sample_data()
        weather = ("CLEAR", "17°C", 0, True)
    else:
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            raise RuntimeError("GITHUB_TOKEN is required to fetch live profile data.")
        profile = fetch_profile(
            token, f"{year}-01-01T00:00:00Z", now.isoformat().replace("+00:00", "Z")
        )
        repos = fetch_public_repositories(token)
        commits = fetch_latest_commits(token, repos)
        weather = fetch_weather()

    collection = profile["contributionsCollection"]
    calendar = collection["contributionCalendar"]
    current, best = streaks(calendar, year)
    stats = {
        "followers": profile["followers"]["totalCount"],
        "stars": sum(int(repo.get("stargazers_count", 0)) for repo in repos),
        "contributions": calendar["totalContributions"],
        "commits": collection.get("totalCommitContributions", calendar["totalContributions"]),
        "prs": collection.get("totalPullRequestContributions", 0),
        "current_streak": current,
        "best_streak": best,
    }
    languages = list(
        dict.fromkeys(repo.get("language") for repo in repos if repo.get("language"))
    )
    avatar_url = profile.get("avatarUrl")
    avatar_small = fetch_avatar_pixels(avatar_url, 16)
    avatar_halftone = fetch_avatar_pixels(avatar_url, 34)

    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "scene.svg").write_text(
        svg_scene(profile, weather, languages, commits) + "\n", encoding="utf-8"
    )
    (assets / "living_identity.svg").write_text(
        svg_living_identity(profile, repos, stats, languages, avatar_halftone) + "\n",
        encoding="utf-8",
    )
    (assets / "profile.svg").write_text(
        svg_profile(profile, repos, stats, year, avatar_small) + "\n", encoding="utf-8"
    )
    (assets / "projects.svg").write_text(svg_projects(repos) + "\n", encoding="utf-8")
    (assets / "activity.svg").write_text(
        svg_activity(calendar, stats, year) + "\n", encoding="utf-8"
    )
    print(
        f"Generated animated pixel-art dashboard from {len(repos)} repositories and {stats['contributions']} contributions."
    )


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, RuntimeError) as exc:
        print(f"Profile dashboard update failed: {exc}", file=sys.stderr)
        sys.exit(1)
