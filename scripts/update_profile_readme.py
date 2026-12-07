#!/usr/bin/env python3
"""Generate continuously animated pixel-art profile SVGs from GitHub, LeetCode & Open-Meteo."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import html
import io
import json
import os
import pathlib
import re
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
LEETCODE_USER = "GoWind_"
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
PINNED_FALLBACK = [
    "FinGuard.io",
    "Agentic_deep_reseacher",
    "Digital_Twin",
    "TalkIt",
]
LOGO_FILES = {
    "finguard.io": "finguard.png",
    "agentic_deep_reseacher": "agentic_deep_reseacher.png",
    "digital_twin": "digital_twin.png",
    "talkit": "talkit.png",
}


def api_json(url: str, token: str | None = None, payload: dict | None = None):
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "pixel-profile-readme",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"GitHub API request failed for {url}: {exc}") from exc


def fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "pixel-profile-readme"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", "ignore")


def fetch_weather():
    query = urllib.parse.urlencode(
        {
            "latitude": "28.6139",
            "longitude": "77.2090",
            "current": "temperature_2m,weather_code,is_day",
            "timezone": "Asia/Kolkata",
        }
    )
    data = json.loads(fetch_text(f"https://api.open-meteo.com/v1/forecast?{query}"))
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
        pinnedItems(first: 6, types: REPOSITORY) {
          nodes { ... on Repository { name } }
        }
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


def fetch_public_contributions():
    """Parse real GitHub contribution calendar from the public contributions endpoint."""
    page = fetch_text(f"https://github.com/users/{LOGIN}/contributions")
    day_matches = re.findall(
        r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="(\d)"', page
    )
    tooltips = re.findall(
        r'for="contribution-day-component-[^"]*"[^>]*>([^<]+)</tool-tip>', page
    )
    total_match = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", page)
    total = int(total_match.group(1).replace(",", "")) if total_match else 0

    counts_by_date: dict[str, int] = {}
    for idx, (date_str, level_str) in enumerate(day_matches):
        count = 0
        if idx < len(tooltips):
            m = re.match(r"(\d+)\s+contribution", tooltips[idx].strip())
            if m:
                count = int(m.group(1))
        if count == 0 and int(level_str) > 0:
            count = int(level_str) * 2
        counts_by_date[date_str] = count

    sorted_days = sorted(counts_by_date.items())
    if not total:
        total = sum(c for _, c in sorted_days)

    weeks = []
    current_week = []
    for date_str, count in sorted_days:
        d = dt.date.fromisoformat(date_str)
        if d.weekday() == 6 and current_week:
            weeks.append({"contributionDays": current_week})
            current_week = []
        current_week.append({"date": date_str, "contributionCount": count})
    if current_week:
        weeks.append({"contributionDays": current_week})

    return {"totalContributions": total, "weeks": weeks}


def fetch_public_pinned() -> list[str]:
    try:
        prof_html = fetch_text(f"https://github.com/{LOGIN}")
        pinned = re.findall(r'class="repo"[^>]*>\s*([^<\s]+)\s*<', prof_html)
        return pinned[:4] if pinned else PINNED_FALLBACK
    except Exception:
        return PINNED_FALLBACK


def fetch_public_repositories(token: str | None = None):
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


def fetch_latest_commits(token: str | None, repos: list):
    commits = []
    recent_repos = sorted(
        repos, key=lambda repo: repo.get("updated_at", ""), reverse=True
    )[:6]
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


def fetch_leetcode():
    query = {
        "query": (
            "query($u:String!){matchedUser(username:$u){username "
            "profile{ranking realName} "
            "submitStatsGlobal{acSubmissionNum{difficulty count}} "
            "userCalendar{streak totalActiveDays}}}"
        ),
        "variables": {"u": LEETCODE_USER},
    }
    req = urllib.request.Request(
        "https://leetcode.com/graphql",
        data=json.dumps(query).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.load(resp).get("data", {}).get("matchedUser") or {}
        ac = {
            item["difficulty"]: int(item["count"])
            for item in (data.get("submitStatsGlobal") or {}).get("acSubmissionNum", [])
        }
        cal = data.get("userCalendar") or {}
        prof = data.get("profile") or {}
        return {
            "username": data.get("username") or LEETCODE_USER,
            "total": ac.get("All", 0),
            "easy": ac.get("Easy", 0),
            "medium": ac.get("Medium", 0),
            "hard": ac.get("Hard", 0),
            "ranking": int(prof.get("ranking") or 0),
            "streak": int(cal.get("streak") or 0),
            "active_days": int(cal.get("totalActiveDays") or 0),
        }
    except Exception:
        return {
            "username": LEETCODE_USER,
            "total": 57,
            "easy": 45,
            "medium": 12,
            "hard": 0,
            "ranking": 2606747,
            "streak": 37,
            "active_days": 38,
        }


def fetch_avatar_pixels(avatar_url: str | None, grid_size: int):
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
            return [[rgb.getpixel((x, y)) for x in range(grid_size)] for y in range(grid_size)]
    except Exception:
        return None


def escape(value) -> str:
    return html.escape(str(value), quote=True)


def shorten(value: str, limit: int) -> str:
    value = " ".join((value or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def streaks(calendar: dict):
    days = sorted(
        (dt.date.fromisoformat(day["date"]), int(day["contributionCount"]))
        for week in calendar.get("weeks", [])
        for day in week.get("contributionDays", [])
    )
    active = {date for date, count in days if count > 0}
    best = run = 0
    previous = None
    for date, count in days:
        if count > 0:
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

    sky_colors = (
        ("#6ab5ed", "#7cc4f5", "#70bcf1", "#65b0e8")
        if is_day
        else ("#111c33", "#15223d", "#131f38", "#0f192e")
    )
    celestial = (
        '<circle cx="185" cy="92" r="14" fill="#ffd64c"/>'
        '<circle cx="185" cy="92" r="20" fill="#ffd64c" opacity=".18">'
        '<animate attributeName="opacity" values="0.14;0.34;0.14" dur="3.5s" repeatCount="indefinite"/>'
        "</circle>"
        if is_day
        else '<circle cx="185" cy="92" r="12" fill="#f3e9b8"/><circle cx="190" cy="89" r="10" fill="#15223d"/>'
        '<rect x="76" y="78" width="3" height="3" fill="#fff8d6">'
        '<animate attributeName="opacity" values="0.2;1;0.2" dur="2.4s" repeatCount="indefinite"/>'
        "</rect>"
        '<rect x="115" y="96" width="3" height="3" fill="#fff8d6">'
        '<animate attributeName="opacity" values="0.2;1;0.2" dur="3.1s" begin="1s" repeatCount="indefinite"/>'
        "</rect>"
        '<rect x="158" y="146" width="3" height="3" fill="#fff8d6">'
        '<animate attributeName="opacity" values="0.2;1;0.2" dur="2.7s" begin="0.5s" repeatCount="indefinite"/>'
        "</rect>"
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

<rect width="846" height="370" rx="16" fill="url(#wall)"/>
<rect width="846" height="292" rx="16" fill="url(#brick)" opacity=".36"/>

<rect x="245" y="15" width="358" height="43" fill="#efe2c7" stroke="#0e1219" stroke-width="6"/>
<text x="424" y="44" text-anchor="middle" fill="#1e1b1a" font-family="monospace" font-size="22" font-weight="bold" letter-spacing="1">{name}</text>

<rect x="48" y="53" width="184" height="142" fill="#222b3c" stroke="#0c121d" stroke-width="9"/>
<g clip-path="url(#winClip)">
  <rect x="60" y="65" width="80" height="60" fill="{sky_colors[0]}"/>
  <rect x="140" y="65" width="80" height="60" fill="{sky_colors[1]}"/>
  <rect x="60" y="125" width="80" height="58" fill="{sky_colors[2]}"/>
  <rect x="140" y="125" width="80" height="58" fill="{sky_colors[3]}"/>
  {celestial}
  <g>
    <path d="M68 82h28v8H68zM74 76h16v6H74z" fill="#f3f7fb" opacity=".92"/>
    <animateTransform attributeName="transform" type="translate" from="-50 0" to="175 0" dur="16s" repeatCount="indefinite"/>
  </g>
  <g>
    <path d="M70 144h34v8H70zM78 138h18v6H78z" fill="#eef4fa" opacity=".78"/>
    <animateTransform attributeName="transform" type="translate" from="-60 0" to="175 0" dur="24s" begin="-10s" repeatCount="indefinite"/>
  </g>
  {rain_layer}
</g>
<rect x="136" y="61" width="8" height="126" fill="#222b3c"/>
<rect x="56" y="123" width="168" height="8" fill="#222b3c"/>
<rect x="46" y="196" width="190" height="10" fill="#64432f"/>
<text x="141" y="221" text-anchor="middle" fill="#b9c3d2" font-family="monospace" font-size="8.5" letter-spacing="1">{escape(condition)} · {escape(temperature)} · DELHI</text>

<circle cx="789" cy="50" r="25" fill="#e7dfc9" stroke="#0e1219" stroke-width="5"/>
<circle cx="789" cy="50" r="2" fill="#252633"/>
<line x1="789" y1="50" x2="789" y2="38" stroke="#252633" stroke-width="3.5" transform="rotate({hour_angle:.1f} 789 50)"/>
<line x1="789" y1="50" x2="789" y2="31" stroke="#252633" stroke-width="2.5" transform="rotate({minute_angle:.1f} 789 50)"/>
<line x1="789" y1="50" x2="789" y2="30" stroke="#c94f4f" stroke-width="1.5">
  <animateTransform attributeName="transform" type="rotate" from="0 789 50" to="360 789 50" dur="60s" repeatCount="indefinite"/>
</line>
<text x="789" y="88" text-anchor="middle" fill="#bdc5d0" font-family="monospace" font-size="9">{clock} IST</text>

<rect x="665" y="151" width="157" height="9" fill="#60422f"/>
{''.join(books)}
<rect x="674" y="151" width="145" height="8" fill="#765137"/>
<rect x="665" y="212" width="157" height="8" fill="#60422f"/>
<rect x="692" y="194" width="18" height="18" fill="#3a4c63"/>
<rect x="720" y="186" width="12" height="26" fill="#d9a441"/>
<rect x="748" y="198" width="24" height="14" fill="#4f6d7a"/>

<polygon points="274,142 325,142 355,255 245,255" fill="#ffd970" opacity=".2">
  <animate attributeName="opacity" values="0.16;0.30;0.16" dur="4s" repeatCount="indefinite"/>
</polygon>
<rect x="284" y="114" width="32" height="26" fill="#ecc84b" stroke="#0f151f" stroke-width="3"/>
<rect x="296" y="140" width="6" height="115" fill="#394352"/>
<rect x="282" y="249" width="34" height="6" fill="#2a323e"/>

<rect x="300" y="75" width="330" height="170" fill="#333d4b" stroke="#111823" stroke-width="9"/>
<rect x="313" y="88" width="304" height="142" fill="#07100f"/>
<rect x="313" y="88" width="304" height="142" fill="#0b2117" opacity=".45"/>
<text x="328" y="103" fill="#70e293" font-family="monospace" font-size="9" font-weight="bold">GITHUB / RECENT COMMITS</text>
<line x1="324" y1="108" x2="604" y2="108" stroke="#183a28" stroke-width="1"/>
<g clip-path="url(#termClip)">
  <g>
    {''.join(scrolling_rows)}
    <animateTransform attributeName="transform" type="translate" from="0 0" to="0 -{loop_h}" dur="12s" repeatCount="indefinite"/>
  </g>
</g>
<rect x="328" y="216" width="6" height="10" fill="#70e293">
  <animate attributeName="opacity" values="1;0;1" calcMode="discrete" dur="1s" repeatCount="indefinite"/>
</rect>
<rect x="420" y="245" width="85" height="14" fill="#313b49"/>

<rect x="263" y="255" width="382" height="17" fill="#68452f"/>
<rect x="272" y="272" width="12" height="56" fill="#523927"/>
<rect x="624" y="272" width="12" height="56" fill="#523927"/>
<rect x="244" y="328" width="420" height="12" fill="#3c2c25"/>
<rect x="435" y="266" width="54" height="46" rx="4" fill="#28313e"/>
<rect x="456" y="312" width="12" height="22" fill="#1b212b"/>
<rect x="438" y="332" width="48" height="6" fill="#1b212b"/>

<rect x="576" y="232" width="22" height="23" rx="2" fill="#e6dfd3"/>
<rect x="598" y="238" width="7" height="11" fill="none" stroke="#e6dfd3" stroke-width="3"/>
<rect x="581" y="221" width="4" height="7" fill="#cbd5e1">
  <animateTransform attributeName="transform" type="translate" values="0 0; 0 -20" dur="2.4s" repeatCount="indefinite"/>
  <animate attributeName="opacity" values="0;0.8;0" dur="2.4s" repeatCount="indefinite"/>
</rect>
<rect x="589" y="219" width="4" height="7" fill="#cbd5e1">
  <animateTransform attributeName="transform" type="translate" values="0 0; 0 -20" dur="2.4s" begin="1.2s" repeatCount="indefinite"/>
  <animate attributeName="opacity" values="0;0.8;0" dur="2.4s" begin="1.2s" repeatCount="indefinite"/>
</rect>

<rect x="190" y="294" width="42" height="36" fill="#965a3b"/>
<rect x="186" y="288" width="50" height="8" fill="#78462d"/>
<g>
  <path d="M211 288v-42m0 14-17-10m17 2 17-11m-17 0v-12m0 26 18 2m-18 7-16 5" fill="none" stroke="#39a65c" stroke-width="7"/>
  <animateTransform attributeName="transform" type="rotate" values="-2 211 288; 2.5 211 288; -2 211 288" dur="4.6s" repeatCount="indefinite"/>
</g>

<g>
  <rect x="682" y="311" width="73" height="22" rx="10" fill="#e7a24f"/>
  <rect x="704" y="298" width="43" height="20" rx="8" fill="#f0ad5d"/>
  <rect x="704" y="293" width="12" height="13" fill="#f0ad5d"/>
  <rect x="735" y="293" width="12" height="13" fill="#f0ad5d"/>
  <rect x="711" y="303" width="5" height="2" fill="#382a26"/>
  <rect x="731" y="303" width="5" height="2" fill="#382a26"/>
  <path d="M682 319h-15v8h15m71-9h12v8h-12" fill="none" stroke="#f0ad5d" stroke-width="7"/>
  <animateTransform attributeName="transform" type="translate" values="0 0; 0 -1.5; 0 0" dur="3.2s" repeatCount="indefinite"/>
</g>
<text x="756" y="286" fill="#9ba6b8" font-family="monospace" font-size="14" font-weight="bold">Z
  <animateTransform attributeName="transform" type="translate" values="0 0; 10 -22" dur="2.8s" repeatCount="indefinite"/>
  <animate attributeName="opacity" values="0;0.9;0" dur="2.8s" repeatCount="indefinite"/>
</text>
<text x="770" y="274" fill="#9ba6b8" font-family="monospace" font-size="11" font-weight="bold">z
  <animateTransform attributeName="transform" type="translate" values="0 0; 10 -22" dur="2.8s" begin="1.4s" repeatCount="indefinite"/>
  <animate attributeName="opacity" values="0;0.9;0" dur="2.8s" begin="1.4s" repeatCount="indefinite"/>
</text>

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
                f'<circle cx="{x + 155}" cy="356" r="2.5" fill="#4d88ff">'
                f'<animate attributeName="opacity" values="0.35;1;0.35" dur="2.2s" begin="{idx * 0.4:.1f}s" repeatCount="indefinite"/>'
                f"</circle>"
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

<rect width="846" height="410" rx="16" fill="#0a0f18" stroke="#1d283a"/>
<rect width="846" height="410" rx="16" fill="url(#grid)" opacity=".75"/>
<rect x="0" y="0" width="846" height="46" fill="url(#scanGrad)">
  <animateTransform attributeName="transform" type="translate" from="0 -60" to="0 420" dur="6.5s" repeatCount="indefinite"/>
</rect>

<text x="46" y="38" fill="#6f8099" font-family="monospace" font-size="10" letter-spacing="2">CUSTOM STUDIO / LIVING IDENTITY</text>
<circle cx="672" cy="34" r="3.5" fill="#3fe070">
  <animate attributeName="opacity" values="0.35;1;0.35" dur="2s" repeatCount="indefinite"/>
</circle>
<text x="684" y="38" fill="#8b9ab0" font-family="monospace" font-size="10">@{LOGIN}</text>

<text x="46" y="106" fill="#4d88ff" font-family="monospace" font-size="11" letter-spacing="2.2">HELLO, WORLD. I&apos;M<tspan> _<animate attributeName="opacity" values="1;0;1" calcMode="discrete" dur="1s" repeatCount="indefinite"/></tspan></text>
<text x="46" y="166" fill="url(#dotFont)" font-family="monospace" font-size="56" font-weight="bold" letter-spacing="2">{first_name}</text>
<text x="46" y="224" fill="url(#dotFont)" font-family="monospace" font-size="56" font-weight="bold" letter-spacing="2">{last_name}</text>
<text x="46" y="264" fill="#d5dfed" font-family="monospace" font-size="14">{lang_line}</text>
<text x="46" y="288" fill="#6e7f96" font-family="monospace" font-size="11">{location} · DTU</text>

<g>
  <circle cx="655" cy="175" r="126" fill="none" stroke="#223554" stroke-width="1.2" stroke-dasharray="18 10 6 10">
    <animateTransform attributeName="transform" type="rotate" from="0 655 175" to="360 655 175" dur="28s" repeatCount="indefinite"/>
  </circle>
  <circle cx="655" cy="175" r="115" fill="none" stroke="#36598f" stroke-width="1" stroke-dasharray="40 24 8 24" opacity=".8">
    <animateTransform attributeName="transform" type="rotate" from="360 655 175" to="0 655 175" dur="20s" repeatCount="indefinite"/>
  </circle>
  {''.join(dots)}
</g>

<line x1="46" y1="318" x2="800" y2="318" stroke="#1e2a3d" stroke-width="1"/>
{''.join(stat_nodes)}
<text x="800" y="394" text-anchor="end" fill="#4b5a70" font-family="monospace" font-size="8.5">live github identity</text>
</svg>'''


def svg_profile(profile: dict, repos: list, stats: dict, avatar_grid: list | None):
    name = escape(profile.get("name") or profile["login"])
    location = escape(profile.get("location") or "Delhi")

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
        ("CONTRIBUTIONS", stats["contributions"]),
        ("CURRENT STREAK", f'{stats["current_streak"]}D'),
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

<rect x="1" y="1" width="844" height="168" rx="14" fill="#131922" stroke="#242e3b"/>
<text x="30" y="34" fill="#42d36c" font-family="monospace" font-size="14" font-weight="bold">&gt; ABOUT<tspan>_<animate attributeName="opacity" values="1;0;1" calcMode="discrete" dur="1s" repeatCount="indefinite"/></tspan></text>
<text x="30" y="68" fill="#f2f5fa" font-family="Arial,sans-serif" font-size="23" font-weight="bold">{name}</text>
<text x="30" y="95" fill="#c1c8d3" font-family="Arial,sans-serif" font-size="13">{escape(BIO_LINE_1)}</text>
<text x="30" y="114" fill="#a7b0bd" font-family="Arial,sans-serif" font-size="12.5">{escape(BIO_LINE_2)}</text>
<text x="30" y="142" fill="#8791a0" font-family="monospace" font-size="10.5">{location} · {stats["followers"]} followers · {len(repos)} repositories · ★ {stats["stars"]} stars</text>

<rect x="744" y="30" width="72" height="72" fill="#1e2736" stroke="#dce4ec" stroke-width="3"/>
{''.join(avatar_pixels)}
<circle cx="814" cy="100" r="5" fill="#42d36c" stroke="#131922" stroke-width="2">
  <animate attributeName="opacity" values="0.45;1;0.45" dur="2s" repeatCount="indefinite"/>
</circle>

<rect x="1" y="182" width="844" height="80" rx="14" fill="#131922" stroke="#242e3b"/>
{''.join(bar_nodes)}
</svg>'''


def load_logo_data_uri(repo_name: str) -> str | None:
    fname = LOGO_FILES.get(repo_name.lower())
    if not fname:
        return None
    path = ROOT / "assets" / "logos" / fname
    if not path.exists():
        return None
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def svg_projects(repos: list, pinned_names: list[str]):
    by_name = {repo["name"].lower(): repo for repo in repos}
    projects = []
    for pname in pinned_names:
        repo = by_name.get(pname.lower())
        if repo:
            projects.append(repo)
    if len(projects) < 4:
        seen = {r["name"].lower() for r in projects}
        extra = sorted(
            (r for r in repos if r["name"].lower() != LOGIN.lower() and r["name"].lower() not in seen),
            key=lambda r: (r.get("stargazers_count", 0), r.get("updated_at", "")),
            reverse=True,
        )
        projects.extend(extra[: 4 - len(projects)])
    projects = projects[:4]

    clip_defs = []
    cards = []
    project_cards = []
    for index, repo in enumerate(projects):
        x = 22 + (index % 2) * 411
        y = 55 + (index // 2) * 139
        color = LANGUAGE_COLORS.get(repo.get("language"), "#3683b6")
        title = escape(shorten(repo["name"], 26))
        desc = shorten(repo.get("description") or "Open-source project in progress.", 74)
        language = escape(repo.get("language") or "Code")
        stars = int(repo.get("stargazers_count", 0))
        delay = f"{index * 0.45:.2f}s"

        logo_uri = load_logo_data_uri(repo["name"])
        lx, ly, ls = x + 17, y + 19, 74
        clip_id = f"logoClip{index}"
        clip_defs.append(f'<clipPath id="{clip_id}"><rect x="{lx}" y="{ly}" width="{ls}" height="{ls}" rx="12"/></clipPath>')

        if logo_uri:
            icon_block = (
                f'<g>'
                f'<rect x="{lx - 2}" y="{ly - 2}" width="{ls + 4}" height="{ls + 4}" rx="14" fill="none" stroke="{color}" stroke-width="2" opacity=".4">'
                f'<animate attributeName="opacity" values="0.25;0.85;0.25" dur="2.6s" begin="{delay}" repeatCount="indefinite"/>'
                f'</rect>'
                f'<image href="{logo_uri}" x="{lx}" y="{ly}" width="{ls}" height="{ls}" clip-path="url(#{clip_id})" preserveAspectRatio="xMidYMid slice"/>'
                f'<animateTransform attributeName="transform" type="translate" values="0 0; 0 -3; 0 0" dur="3s" begin="{delay}" repeatCount="indefinite"/>'
                f'</g>'
            )
        else:
            seed = hashlib.sha256(repo["name"].encode()).digest()
            pixels = []
            for row in range(6):
                for col in range(3):
                    if (seed[(row * 3 + col) % len(seed)] >> ((row + col) % 5)) & 1:
                        for mirror_col in (col, 5 - col):
                            pixels.append(
                                f'<rect x="{x + 25 + mirror_col * 8}" y="{y + 23 + row * 8}" width="7" height="7" fill="{color}"/>'
                            )
            icon_block = (
                f'<rect x="{x + 15}" y="{y + 17}" width="78" height="78" rx="8" fill="{color}" opacity=".18"/>'
                f'<g>{"".join(pixels)}'
                f'<animateTransform attributeName="transform" type="translate" values="0 0; 0 -3; 0 0" dur="2.8s" begin="{delay}" repeatCount="indefinite"/>'
                f"</g>"
            )

        card_markup = (
            f'<rect x="{x}" y="{y}" width="397" height="126" rx="12" fill="#131922" stroke="#242e3b"/>'
            f'{icon_block}'
            f'<text x="{x + 111}" y="{y + 35}" fill="#eef1f6" font-family="monospace" font-size="13" font-weight="bold">{title}</text>'
            f'<text x="{x + 111}" y="{y + 59}" fill="#9ba4b0" font-family="Arial,sans-serif" font-size="11">{escape(desc[:38])}</text>'
            f'<text x="{x + 111}" y="{y + 76}" fill="#9ba4b0" font-family="Arial,sans-serif" font-size="11">{escape(desc[38:])}</text>'
            f'<text x="{x + 112}" y="{y + 108}" fill="#42d36c" font-family="monospace" font-size="11">★ {stars}'
            f'<animate attributeName="opacity" values="0.65;1;0.65" dur="2.4s" begin="{delay}" repeatCount="indefinite"/>'
            f"</text>"
            f'<rect x="{x + 290}" y="{y + 98}" width="12" height="12" rx="2" fill="{color}"/>'
            f'<text x="{x + 309}" y="{y + 108}" fill="#a9b1bc" font-family="Arial,sans-serif" font-size="10.5">{language}</text>'
        )
        cards.append(card_markup)
        project_cards.append(
            (
                repo["name"],
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x} {y} 397 126" role="img" aria-labelledby="title">'
                f'<title id="title">{title}</title><defs>{clip_defs[-1]}</defs>{card_markup}</svg>',
            )
        )

    combined_svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 345" role="img" aria-labelledby="title">
<title id="title">Pinned GitHub projects for {LOGIN}</title>
<defs>{''.join(clip_defs)}</defs>
<rect width="846" height="345" rx="15" fill="#0d1117"/>
<text x="22" y="34" fill="#42d36c" font-family="monospace" font-size="17" font-weight="bold">&gt; PROJECTS<tspan>_<animate attributeName="opacity" values="1;0;1" calcMode="discrete" dur="1s" repeatCount="indefinite"/></tspan></text>
<path d="M165 28H820" stroke="#252c35" stroke-dasharray="4 5"/>
{''.join(cards)}
</svg>'''
    return combined_svg, project_cards


def svg_activity(calendar: dict, stats: dict):
    weeks = calendar.get("weeks", [])[-52:]
    cell, gap, left, top = 8, 3, 30, 58
    shades = ["#1a222d", "#0c4428", "#116a37", "#1a9e50", "#3ed76f"]
    cells = []
    labels = []
    seen_months = set()
    for week_index, week in enumerate(weeks):
        for day in week.get("contributionDays", []):
            date = dt.date.fromisoformat(day["date"])
            ym = (date.year, date.month)
            if date.day <= 7 and ym not in seen_months:
                seen_months.add(ym)
                labels.append(
                    f'<text x="{left + week_index * (cell + gap)}" y="43" fill="#8993a1" font-family="monospace" font-size="8">{date.strftime("%b").upper()}</text>'
                )
            count = int(day["contributionCount"])
            level = 0 if count == 0 else min(4, 1 + count // 3)
            y = top + ((date.weekday() + 1) % 7) * (cell + gap)
            pulse = ""
            if level >= 2:
                delay = ((week_index + date.weekday()) % 5) * 0.5
                pulse = f'<animate attributeName="opacity" values="1;0.38;1" dur="2.4s" begin="{delay:.2f}s" repeatCount="indefinite"/>'
            cells.append(
                f'<rect x="{left + week_index * (cell + gap)}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{shades[level]}">'
                f"{pulse}<title>{date.isoformat()}: {count} contributions</title></rect>"
            )
    current, best = stats["current_streak"], stats["best_streak"]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="846" height="238" viewBox="0 0 846 238" role="img" aria-labelledby="title" shape-rendering="crispEdges">
<title id="title">Live GitHub contribution activity</title>
<defs>
  <linearGradient id="actScan" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0%" stop-color="#42d36c" stop-opacity="0"/>
    <stop offset="50%" stop-color="#42d36c" stop-opacity="0.22"/>
    <stop offset="100%" stop-color="#42d36c" stop-opacity="0"/>
  </linearGradient>
  <clipPath id="gridClip">
    <rect x="28" y="56" width="576" height="112"/>
  </clipPath>
</defs>
<rect x="1" y="1" width="844" height="236" rx="15" fill="#131922" stroke="#242e3b"/>
<text x="28" y="27" fill="#42d36c" font-family="monospace" font-size="14" font-weight="bold">&gt; ACTIVITY<tspan>_<animate attributeName="opacity" values="1;0;1" calcMode="discrete" dur="1s" repeatCount="indefinite"/></tspan></text>
<text x="30" y="53" fill="#8993a1" font-family="monospace" font-size="8">LAST 12 MONTHS</text>
{''.join(labels)}
<g transform="translate(0 58) scale(1 1.4) translate(0 -58)">
{''.join(cells)}
</g>
<g clip-path="url(#gridClip)">
  <rect x="0" y="56" width="38" height="112" fill="url(#actScan)">
    <animateTransform attributeName="transform" type="translate" from="0 0" to="610 0" dur="7s" repeatCount="indefinite"/>
  </rect>
</g>
<text x="675" y="68" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">CURRENT STREAK</text>
<text x="675" y="92" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="19" font-weight="bold">{current} day{"s" if current != 1 else ""}</text>
<text x="675" y="125" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">BEST STREAK</text>
<text x="675" y="149" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="19" font-weight="bold">{best} day{"s" if best != 1 else ""}</text>
<text x="675" y="181" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">LAST 12 MONTHS</text>
<text x="675" y="207" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="20" font-weight="bold">{calendar["totalContributions"]}</text>
</svg>'''


def svg_leetcode(lc: dict):
    total = max(1, lc["total"])
    easy_w = max(8, round((lc["easy"] / total) * 290)) if lc["easy"] else 0
    med_w = max(8, round((lc["medium"] / total) * 290)) if lc["medium"] else 0
    hard_w = max(8, round((lc["hard"] / total) * 290)) if lc["hard"] else 0

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 218" role="img" aria-labelledby="title">
<title id="title">LeetCode statistics for {escape(lc["username"])}</title>
<rect x="1" y="1" width="844" height="216" rx="15" fill="#131922" stroke="#242e3b"/>

<text x="28" y="36" fill="#ffa116" font-family="monospace" font-size="14" font-weight="bold">&gt; LEETCODE<tspan>_<animate attributeName="opacity" values="1;0;1" calcMode="discrete" dur="1s" repeatCount="indefinite"/></tspan></text>
<circle cx="712" cy="31" r="3.5" fill="#ffa116">
  <animate attributeName="opacity" values="0.35;1;0.35" dur="2s" repeatCount="indefinite"/>
</circle>
<text x="724" y="35" fill="#9ba6b8" font-family="monospace" font-size="11">@{escape(lc["username"])}</text>

<!-- Total Solved Ring -->
<circle cx="105" cy="126" r="52" fill="none" stroke="#1e2938" stroke-width="10"/>
<circle cx="105" cy="126" r="52" fill="none" stroke="#ffa116" stroke-width="10" stroke-linecap="round" stroke-dasharray="220 110">
  <animateTransform attributeName="transform" type="rotate" from="0 105 126" to="360 105 126" dur="14s" repeatCount="indefinite"/>
</circle>
<text x="105" y="128" text-anchor="middle" fill="#f1f5f9" font-family="monospace" font-size="28" font-weight="bold">{lc["total"]}</text>
<text x="105" y="148" text-anchor="middle" fill="#8993a4" font-family="monospace" font-size="9.5" letter-spacing="1">SOLVED</text>

<!-- Difficulty Breakdown -->
<text x="210" y="82" fill="#00b8a3" font-family="monospace" font-size="11" font-weight="bold">EASY</text>
<text x="500" y="82" text-anchor="end" fill="#e2e8f0" font-family="monospace" font-size="11" font-weight="bold">{lc["easy"]}</text>
<rect x="210" y="90" width="290" height="8" rx="4" fill="#1d2633"/>
<rect x="210" y="90" width="{easy_w}" height="8" rx="4" fill="#00b8a3">
  <animate attributeName="width" from="0" to="{easy_w}" dur="1.2s" fill="freeze"/>
</rect>

<text x="210" y="123" fill="#ffc01e" font-family="monospace" font-size="11" font-weight="bold">MEDIUM</text>
<text x="500" y="123" text-anchor="end" fill="#e2e8f0" font-family="monospace" font-size="11" font-weight="bold">{lc["medium"]}</text>
<rect x="210" y="131" width="290" height="8" rx="4" fill="#1d2633"/>
<rect x="210" y="131" width="{med_w}" height="8" rx="4" fill="#ffc01e">
  <animate attributeName="width" from="0" to="{med_w}" dur="1.4s" fill="freeze"/>
</rect>

<text x="210" y="164" fill="#ff375f" font-family="monospace" font-size="11" font-weight="bold">HARD</text>
<text x="500" y="164" text-anchor="end" fill="#e2e8f0" font-family="monospace" font-size="11" font-weight="bold">{lc["hard"]}</text>
<rect x="210" y="172" width="290" height="8" rx="4" fill="#1d2633"/>
<rect x="210" y="172" width="{hard_w}" height="8" rx="4" fill="#ff375f"/>

<!-- Right Metrics -->
<line x1="548" y1="68" x2="548" y2="188" stroke="#222d3d" stroke-width="1"/>
<text x="582" y="88" fill="#8993a4" font-family="monospace" font-size="9.5" letter-spacing="1">STREAK</text>
<text x="582" y="114" fill="#f1f5f9" font-family="monospace" font-size="22" font-weight="bold">{lc["streak"]} days</text>
<text x="582" y="148" fill="#8993a4" font-family="monospace" font-size="9.5" letter-spacing="1">ACTIVE DAYS</text>
<text x="582" y="174" fill="#f1f5f9" font-family="monospace" font-size="22" font-weight="bold">{lc["active_days"]}</text>
<text x="724" y="148" fill="#8993a4" font-family="monospace" font-size="9.5" letter-spacing="1">RANKING</text>
<text x="724" y="174" fill="#f1f5f9" font-family="monospace" font-size="16" font-weight="bold">#{lc["ranking"]:,}</text>
</svg>'''


def fetch_public_data():
    user = api_json(f"{API}/users/{LOGIN}")
    repos = fetch_public_repositories(None)
    commits = fetch_latest_commits(None, repos)
    calendar = fetch_public_contributions()
    pinned = fetch_public_pinned()
    profile = {
        "login": user.get("login", LOGIN),
        "name": user.get("name") or "Govind Upadhyay",
        "location": user.get("location") or "Delhi",
        "avatarUrl": user.get("avatar_url") or f"https://avatars.githubusercontent.com/{LOGIN}",
        "followers": {"totalCount": int(user.get("followers", 0))},
        "pinnedItems": {"nodes": [{"name": n} for n in pinned]},
        "contributionsCollection": {
            "totalCommitContributions": calendar["totalContributions"],
            "totalPullRequestContributions": 0,
            "contributionCalendar": calendar,
        },
    }
    return profile, repos, commits


def main():
    parser = argparse.ArgumentParser(description="Render animated pixel-art profile SVGs.")
    parser.add_argument(
        "--public",
        action="store_true",
        help="Render using unauthenticated public GitHub endpoints + LeetCode + Open-Meteo.",
    )
    args = parser.parse_args()

    now = dt.datetime.now(dt.timezone.utc)
    if args.public:
        profile, repos, commits = fetch_public_data()
    else:
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            raise RuntimeError("GITHUB_TOKEN is required (or pass --public).")
        start = (now - dt.timedelta(days=365)).isoformat().replace("+00:00", "Z")
        profile = fetch_profile(token, start, now.isoformat().replace("+00:00", "Z"))
        repos = fetch_public_repositories(token)
        commits = fetch_latest_commits(token, repos)

    weather = fetch_weather()
    leetcode = fetch_leetcode()

    collection = profile["contributionsCollection"]
    calendar = collection["contributionCalendar"]
    current, best = streaks(calendar)
    stats = {
        "followers": profile["followers"]["totalCount"],
        "stars": sum(int(repo.get("stargazers_count", 0)) for repo in repos),
        "contributions": calendar["totalContributions"],
        "current_streak": current,
        "best_streak": best,
    }
    pinned_names = [
        node["name"]
        for node in (profile.get("pinnedItems") or {}).get("nodes", [])
        if node and node.get("name")
    ] or PINNED_FALLBACK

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
        svg_profile(profile, repos, stats, avatar_small) + "\n", encoding="utf-8"
    )
    projects_svg, project_cards = svg_projects(repos, pinned_names)
    (assets / "projects.svg").write_text(projects_svg + "\n", encoding="utf-8")
    project_cards_dir = assets / "project-cards"
    project_cards_dir.mkdir(exist_ok=True)
    for repo_name, card_svg in project_cards:
        filename = re.sub(r"[^a-z0-9._-]+", "-", repo_name.lower()).strip("-")
        (project_cards_dir / f"{filename}.svg").write_text(
            card_svg + "\n", encoding="utf-8"
        )
    (assets / "activity.svg").write_text(
        svg_activity(calendar, stats) + "\n", encoding="utf-8"
    )
    (assets / "leetcode.svg").write_text(
        svg_leetcode(leetcode) + "\n", encoding="utf-8"
    )
    print(
        f"Generated animated dashboard: {len(repos)} repos, {stats['contributions']} contributions, {leetcode['total']} LeetCode solved."
    )


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, RuntimeError) as exc:
        print(f"Profile dashboard update failed: {exc}", file=sys.stderr)
        sys.exit(1)
