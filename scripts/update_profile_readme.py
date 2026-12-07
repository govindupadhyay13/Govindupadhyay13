#!/usr/bin/env python3
"""Generate pixel-art profile panels from GitHub's public API."""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOGIN = "govindupadhyay13"
API = "https://api.github.com"
BIO = (
    "Software Engineering student at DTU focused on AI/ML, deep learning, "
    "NLP, information retrieval, LLMs, and practical AI systems."
)
LANGUAGE_COLORS = {
    "C": "#555555", "C++": "#f34b7d", "CSS": "#563d7c", "HTML": "#e34c26",
    "JavaScript": "#f1e05a", "Python": "#3572a5", "TypeScript": "#3178c6",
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
    query = urllib.parse.urlencode({
        "latitude": "28.6139",
        "longitude": "77.2090",
        "current": "temperature_2m,weather_code",
        "timezone": "Asia/Kolkata",
    })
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
        0: "CLEAR", 1: "MOSTLY CLEAR", 2: "PARTLY CLOUDY", 3: "OVERCAST",
        45: "FOG", 48: "FOG", 51: "DRIZZLE", 53: "DRIZZLE", 55: "DRIZZLE",
        61: "RAIN", 63: "RAIN", 65: "HEAVY RAIN", 71: "SNOW", 73: "SNOW",
        75: "SNOW", 80: "SHOWERS", 81: "SHOWERS", 82: "HEAVY SHOWERS",
        95: "THUNDERSTORM", 96: "THUNDERSTORM", 99: "THUNDERSTORM",
    }
    condition = conditions.get(current.get("weather_code"), "CURRENT WEATHER")
    return condition, f"{round(float(current['temperature_2m']))}°C"


def fetch_profile(token: str, start: str, end: str):
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        login name location followers { totalCount }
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
        messages = "; ".join(error.get("message", "Unknown GraphQL error") for error in result["errors"])
        raise RuntimeError(f"GitHub GraphQL query failed: {messages}")
    profile = result.get("data", {}).get("user")
    if not profile or profile.get("login", "").lower() != LOGIN:
        raise RuntimeError(f"GitHub API did not return the expected profile {LOGIN}.")
    return profile


def fetch_public_repositories(token: str):
    repos = []
    page = 1
    while True:
        url = f"{API}/users/{LOGIN}/repos?type=owner&sort=updated&per_page=100&page={page}"
        batch = api_json(url, token)
        repos.extend(repo for repo in batch if not repo.get("fork"))
        if len(batch) < 100:
            return repos
        page += 1


def fetch_latest_commits(token: str, repos: list):
    commits = []
    recent_repos = sorted(repos, key=lambda repo: repo.get("updated_at", ""), reverse=True)[:8]
    for repo in recent_repos:
        url = f"{API}/repos/{repo['full_name']}/commits?per_page=5"
        for item in api_json(url, token):
            author = item.get("author") or {}
            if author.get("login", "").lower() != LOGIN:
                continue
            details = item.get("commit", {})
            commit_date = (details.get("committer") or details.get("author") or {}).get("date", "")
            if commit_date:
                commits.append((commit_date, repo["name"], details.get("message", "Commit")))
    commits.sort(key=lambda item: item[0], reverse=True)
    return commits[:4]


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


def svg_scene(profile: dict, weather: tuple[str, str], languages: list[str], commits: list):
    condition, temperature = weather
    name = escape((profile.get("name") or profile["login"]).upper())
    clock = dt.datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%H:%M")
    book_colors = ["#4c91c8", "#ecc84b", "#e36c4f", "#8465b1"]
    books = []
    for index, language in enumerate(languages[:4]):
        x = 686 + index * 29
        color = book_colors[index % len(book_colors)]
        label = escape(shorten(language or "CODE", 8).upper())
        books.append(
            f'<rect x="{x}" y="104" width="23" height="43" rx="2" fill="{color}"/>'
            f'<rect x="{x + 4}" y="109" width="15" height="3" fill="#ffffff" opacity=".22"/>'
            f'<text x="{x + 11}" y="140" text-anchor="middle" fill="#111925" font-family="monospace" font-size="5">{label}</text>'
        )
    terminal = []
    if commits:
        for index, (_, repo, message) in enumerate(commits[:4]):
            line = escape(shorten(f"{repo}: {message}", 43))
            terminal.append(f'<text x="332" y="{112 + index * 20}" fill="#70e293" font-family="monospace" font-size="10">$ {line}</text>')
    else:
        terminal = [
            '<text x="332" y="112" fill="#70e293" font-family="monospace" font-size="10">$ git log --oneline</text>',
            '<text x="332" y="132" fill="#a5afc0" font-family="monospace" font-size="10">No recent public commits found.</text>',
        ]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 370" role="img" aria-labelledby="title desc" shape-rendering="crispEdges">
<title id="title">{name} pixel studio</title><desc id="desc">Live pixel-art room with GitHub commits, Delhi weather, and programming language books.</desc>
<defs><linearGradient id="wall" x2="0" y2="1"><stop stop-color="#171e2b"/><stop offset="1" stop-color="#202738"/></linearGradient><pattern id="brick" width="44" height="34" patternUnits="userSpaceOnUse"><path d="M0 33H44M22 0V17M0 17H44M0 0V17" fill="none" stroke="#293142" stroke-width="2"/></pattern></defs>
<rect width="846" height="370" rx="16" fill="url(#wall)"/><rect width="846" height="292" rx="16" fill="url(#brick)" opacity=".34"/>
<rect x="245" y="15" width="358" height="43" fill="#efe2c7" stroke="#0e1219" stroke-width="6"/><text x="424" y="45" text-anchor="middle" fill="#1e1b1a" font-family="monospace" font-size="23" font-weight="bold">{name}</text>
<rect x="48" y="53" width="184" height="142" fill="#222b3c" stroke="#0c121d" stroke-width="9"/><rect x="60" y="65" width="76" height="58" fill="#79c2f3"/><rect x="144" y="65" width="76" height="58" fill="#85cdf7"/><rect x="60" y="131" width="76" height="52" fill="#7fc5f4"/><rect x="144" y="131" width="76" height="52" fill="#77bff0"/>
<circle cx="185" cy="92" r="13" fill="#ffd64c"/><path d="M73 80h28v8H73zM101 80h9v8h-9z" fill="#f3f6f7"/>
<rect x="46" y="196" width="190" height="10" fill="#64432f"/><text x="141" y="220" text-anchor="middle" fill="#b9c3d2" font-family="monospace" font-size="8">{escape(condition)} · {escape(temperature)} · DELHI</text>
<circle cx="789" cy="50" r="25" fill="#e7dfc9" stroke="#0e1219" stroke-width="5"/><path d="M789 32v18l13 6" fill="none" stroke="#252633" stroke-width="4"/><text x="789" y="88" text-anchor="middle" fill="#bdc5d0" font-family="monospace" font-size="9">{clock}</text>
<rect x="665" y="151" width="157" height="9" fill="#60422f"/>{''.join(books)}<rect x="674" y="151" width="145" height="8" fill="#765137"/>
<rect x="300" y="75" width="330" height="170" fill="#333d4b" stroke="#111823" stroke-width="9"/><rect x="313" y="88" width="304" height="142" fill="#07100f"/><rect x="313" y="88" width="304" height="142" fill="#0b2117" opacity=".4"/>
<text x="330" y="103" fill="#70e293" font-family="monospace" font-size="9">GITHUB / RECENT COMMITS</text>{''.join(terminal)}<rect x="420" y="245" width="85" height="14" fill="#313b49"/>
<rect x="263" y="255" width="382" height="17" fill="#68452f"/><rect x="272" y="272" width="12" height="56" fill="#523927"/><rect x="624" y="272" width="12" height="56" fill="#523927"/><rect x="244" y="328" width="420" height="12" fill="#3c2c25"/>
<rect x="237" y="224" width="50" height="36" fill="#965a3b"/><path d="M262 224v-38m0 12-17-10m17 2 17-11m-17 0v-12m0 26 18 2m-18 7-16 5" fill="none" stroke="#39a65c" stroke-width="7"/><rect x="249" y="218" width="28" height="6" fill="#70452e"/>
<rect x="682" y="311" width="73" height="22" rx="10" fill="#e7a24f"/><rect x="704" y="298" width="43" height="20" rx="8" fill="#f0ad5d"/><rect x="704" y="293" width="12" height="13" fill="#f0ad5d"/><rect x="735" y="293" width="12" height="13" fill="#f0ad5d"/><rect x="707" y="300" width="4" height="4" fill="#382a26"/><path d="M682 319h-15v8h15m71-9h12v8h-12" fill="none" stroke="#f0ad5d" stroke-width="7"/><text x="759" y="280" fill="#8993a3" font-family="monospace" font-size="16">z</text><text x="774" y="267" fill="#8993a3" font-family="monospace" font-size="12">z</text>
<rect y="340" width="846" height="30" fill="#171a20"/><rect y="340" width="846" height="7" fill="#64432f"/><path d="M14 356h250m18 0h150m20 0h310" stroke="#2d2928" stroke-width="4"/>
</svg>'''


def svg_profile(profile: dict, repos: list, stats: dict, year: int):
    name = escape(profile.get("name") or profile["login"])
    location = escape(profile.get("location") or "Earth")
    count_text = [
        ("PUBLIC REPOSITORIES", len(repos)),
        ("FOLLOWERS", stats["followers"]),
        ("STARS", stats["stars"]),
        (f"CONTRIBUTIONS · {year}", stats["contributions"]),
    ]
    metrics = "".join(
        f'<text x="{36 + index * 198}" y="169" fill="#8993a1" font-family="monospace" font-size="10" letter-spacing="1">{label}</text>'
        f'<text x="{36 + index * 198}" y="198" fill="#f1f3f7" font-family="monospace" font-size="25">{value}</text>'
        for index, (label, value) in enumerate(count_text)
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 220" role="img" aria-labelledby="title" shape-rendering="crispEdges">
<title id="title">About {name} and live GitHub statistics</title><rect x="1" y="1" width="844" height="218" rx="15" fill="#151c25" stroke="#242d39"/>
<text x="30" y="34" fill="#42d36c" font-family="monospace" font-size="14">› ABOUT</text><text x="30" y="75" fill="#f2f4f8" font-family="Arial,sans-serif" font-size="24" font-weight="bold">{name}</text>
<text x="30" y="101" fill="#c1c7d0" font-family="Arial,sans-serif" font-size="13">Software Engineering at DTU · AI/ML, Deep Learning, NLP &amp; Information Retrieval</text>
<text x="30" y="122" fill="#a9b0ba" font-family="Arial,sans-serif" font-size="12">Building practical AI systems with Python, PyTorch, LLMs, RAG and semantic search.</text>
<text x="30" y="143" fill="#87919e" font-family="monospace" font-size="10">{location} · public GitHub profile · refreshed from API</text>
<rect x="748" y="33" width="68" height="68" fill="#273547" stroke="#dce4ec" stroke-width="4"/><rect x="768" y="44" width="28" height="25" fill="#e9c29e"/><rect x="763" y="40" width="36" height="11" fill="#3b2d2b"/><rect x="758" y="70" width="48" height="23" fill="#4179a6"/><rect x="770" y="51" width="4" height="4" fill="#18202c"/><rect x="789" y="51" width="4" height="4" fill="#18202c"/>
<path d="M30 154H816" stroke="#2a3441"/>{metrics}
</svg>'''


def svg_projects(repos: list):
    language_colors = LANGUAGE_COLORS
    projects = sorted(
        (repo for repo in repos if repo["name"].lower() != LOGIN.lower()),
        key=lambda repo: (repo.get("stargazers_count", 0), repo.get("updated_at", "")),
        reverse=True,
    )[:4]
    cards = []
    for index, repo in enumerate(projects):
        x = 22 + (index % 2) * 411
        y = 55 + (index // 2) * 139
        color = language_colors.get(repo.get("language"), "#3683b6")
        seed = hashlib.sha256(repo["name"].encode()).digest()
        pixels = []
        for row in range(6):
            for col in range(6):
                if (seed[(row * 6 + col) % len(seed)] >> ((row + col) % 5)) & 1:
                    pixels.append(
                        f'<rect x="{x + 24 + col * 8}" y="{y + 22 + row * 8}" width="6" height="6" fill="{color}"/>'
                    )
        title = escape(shorten(repo["name"], 26))
        desc = shorten(repo.get("description") or "Open-source project in progress.", 75)
        language = escape(repo.get("language") or "Code")
        stars = int(repo.get("stargazers_count", 0))
        cards.append(
            f'<rect x="{x}" y="{y}" width="397" height="126" rx="12" fill="#151c25" stroke="#252e39"/>'
            f'<rect x="{x + 15}" y="{y + 17}" width="78" height="78" rx="8" fill="{color}" opacity=".2"/>'
            f'{"".join(pixels)}'
            f'<text x="{x + 111}" y="{y + 35}" fill="#eef1f6" font-family="monospace" font-size="13" font-weight="bold">{title}</text>'
            f'<text x="{x + 111}" y="{y + 60}" fill="#9ba4b0" font-family="Arial,sans-serif" font-size="11">{escape(desc[:38])}</text>'
            f'<text x="{x + 111}" y="{y + 77}" fill="#9ba4b0" font-family="Arial,sans-serif" font-size="11">{escape(desc[38:])}</text>'
            f'<text x="{x + 112}" y="{y + 108}" fill="#42d36c" font-family="monospace" font-size="11">★ {stars}</text>'
            f'<rect x="{x + 290}" y="{y + 98}" width="12" height="12" fill="{color}"/>'
            f'<text x="{x + 309}" y="{y + 108}" fill="#a9b1bc" font-family="Arial,sans-serif" font-size="10">{language}</text>'
        )
    if not cards:
        cards.append('<text x="35" y="105" fill="#a9b1bc" font-family="monospace" font-size="14">No public projects found.</text>')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 345" role="img" aria-labelledby="title" shape-rendering="crispEdges">
<title id="title">Live GitHub projects for {LOGIN}</title><rect width="846" height="345" rx="15" fill="#0d1117"/>
<text x="22" y="34" fill="#42d36c" font-family="monospace" font-size="18">› PROJECTS</text><path d="M150 28H820" stroke="#252c35" stroke-dasharray="4 5"/>{''.join(cards)}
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
            cells.append(
                f'<rect x="{left + week_index * (cell + gap)}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{shades[level]}"><title>{date.isoformat()}: {count} contributions</title></rect>'
            )
    current, best = stats["current_streak"], stats["best_streak"]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 846 238" role="img" aria-labelledby="title" shape-rendering="crispEdges">
<title id="title">GitHub contribution activity in {year}</title><rect x="1" y="1" width="844" height="236" rx="15" fill="#151c25" stroke="#242d39"/>
<text x="28" y="35" fill="#42d36c" font-family="monospace" font-size="14">› ACTIVITY</text><text x="30" y="54" fill="#8993a1" font-family="monospace" font-size="8">THIS YEAR</text>{''.join(labels)}{''.join(cells)}
<text x="675" y="68" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">CURRENT STREAK</text><text x="675" y="92" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="19" font-weight="bold">{current} day{"s" if current != 1 else ""}</text>
<text x="675" y="125" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">BEST STREAK · {year}</text><text x="675" y="149" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="19" font-weight="bold">{best} day{"s" if best != 1 else ""}</text>
<text x="675" y="181" fill="#8993a1" font-family="monospace" font-size="9" letter-spacing="1">PUBLIC CONTRIBUTIONS</text><text x="675" y="207" fill="#f1f3f7" font-family="Arial,sans-serif" font-size="20" font-weight="bold">{calendar["totalContributions"]}</text>
</svg>'''


def main():
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is required to fetch live profile data.")
    now = dt.datetime.now(dt.timezone.utc)
    year = now.year
    profile = fetch_profile(token, f"{year}-01-01T00:00:00Z", now.isoformat().replace("+00:00", "Z"))
    repos = fetch_public_repositories(token)
    commits = fetch_latest_commits(token, repos)
    weather = fetch_weather()
    calendar = profile["contributionsCollection"]["contributionCalendar"]
    current, best = streaks(calendar, year)
    stats = {
        "followers": profile["followers"]["totalCount"],
        "stars": sum(int(repo.get("stargazers_count", 0)) for repo in repos),
        "contributions": calendar["totalContributions"],
        "current_streak": current,
        "best_streak": best,
    }
    languages = list(dict.fromkeys(repo.get("language") for repo in repos if repo.get("language")))
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "scene.svg").write_text(svg_scene(profile, weather, languages, commits) + "\n", encoding="utf-8")
    (assets / "profile.svg").write_text(svg_profile(profile, repos, stats, year) + "\n", encoding="utf-8")
    (assets / "projects.svg").write_text(svg_projects(repos) + "\n", encoding="utf-8")
    (assets / "activity.svg").write_text(svg_activity(calendar, stats, year) + "\n", encoding="utf-8")
    print(f"Generated pixel-art dashboard from {len(repos)} public repositories and {stats['contributions']} public contributions.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, RuntimeError) as exc:
        print(f"Profile dashboard update failed: {exc}", file=sys.stderr)
        sys.exit(1)
