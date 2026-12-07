#!/usr/bin/env python3
"""Refresh the profile README and SVG dashboard from GitHub APIs."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.sax.saxutils

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOGIN = "govindupadhyay13"
README = ROOT / "README.md"
START = "<!-- LIVE_PROFILE:START -->"
END = "<!-- LIVE_PROFILE:END -->"
API = "https://api.github.com"


def request_json(url: str, token: str | None = None, payload: dict | None = None):
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-readme-generator"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        detail = getattr(exc, "reason", str(exc))
        raise RuntimeError(f"API request failed for {url}: {detail}") from exc


def get_profile(token: str, year_start: str, now: str):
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
    data = request_json(
        "https://api.github.com/graphql",
        token,
        {"query": query, "variables": {"login": LOGIN, "from": year_start, "to": now}},
    )
    if data.get("errors"):
        raise RuntimeError("GitHub GraphQL error: " + "; ".join(e.get("message", "unknown error") for e in data["errors"]))
    user = data.get("data", {}).get("user")
    if not user or user.get("login", "").lower() != LOGIN:
        raise RuntimeError(f"GitHub token did not return the expected profile ({LOGIN}).")
    return user


def get_public_repositories(token: str):
    repos = []
    page = 1
    while True:
        url = f"{API}/users/{LOGIN}/repos?type=owner&sort=updated&per_page=100&page={page}"
        batch = request_json(url, token)
        repos.extend(repo for repo in batch if not repo.get("fork"))
        if len(batch) < 100:
            return repos
        page += 1


def get_latest_commits(token: str, repos: list):
    commits = []
    recently_updated = sorted(repos, key=lambda repo: repo.get("updated_at", ""), reverse=True)[:8]
    for repo in recently_updated:
        url = f"{API}/repos/{repo['full_name']}/commits?author={LOGIN}&per_page=3"
        for item in request_json(url, token):
            details = item.get("commit", {})
            committer = details.get("committer") or details.get("author") or {}
            date = committer.get("date", "")
            if date:
                commits.append((date, repo, item, details))
    commits.sort(key=lambda result: result[0], reverse=True)
    return commits[:3]


def get_weather():
    query = urllib.parse.urlencode({
        "latitude": "28.6139", "longitude": "77.2090",
        "current": "temperature_2m,weather_code", "timezone": "Asia/Kolkata",
    })
    data = request_json(f"https://api.open-meteo.com/v1/forecast?{query}")
    current = data.get("current")
    if not current:
        raise RuntimeError("Weather API response did not include current conditions.")
    descriptions = {
        0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Rime fog", 51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
        61: "Light rain", 63: "Rain", 65: "Heavy rain", 71: "Light snow", 73: "Snow",
        75: "Heavy snow", 80: "Rain showers", 81: "Rain showers", 82: "Heavy showers",
        95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with hail",
    }
    code = current.get("weather_code")
    condition = descriptions.get(code, "Current conditions")
    return f"{condition} · {round(float(current['temperature_2m']))}°C"


def streaks(calendar: dict, year: int):
    days = sorted(
        (dt.date.fromisoformat(day["date"]), int(day["contributionCount"]))
        for week in calendar.get("weeks", [])
        for day in week.get("contributionDays", [])
        if dt.date.fromisoformat(day["date"]).year == year
    )
    best = run = 0
    previous = None
    active_dates = set()
    for date, count in days:
        if count:
            run = run + 1 if previous and date == previous + dt.timedelta(days=1) else 1
            best = max(best, run)
            active_dates.add(date)
            previous = date
        else:
            run = 0
            previous = None
    today = dt.date.today()
    cursor = today if today in active_dates else today - dt.timedelta(days=1)
    current = 0
    while cursor in active_dates:
        current += 1
        cursor -= dt.timedelta(days=1)
    return current, best


def svg_header(profile: dict, stats: dict, weather: str, languages: list[str]):
    esc = xml.sax.saxutils.escape
    name = esc(profile.get("name") or profile["login"])
    location = esc(profile.get("location") or "Earth")
    weather = esc(weather)
    language_line = esc(" / ".join(languages[:4]) or "Open source / AI / Software")
    labels = [
        ("PUBLIC REPOS", str(stats["repos"])),
        ("STARS", str(stats["stars"])),
        ("PUBLIC CONTRIBUTIONS THIS YEAR", str(stats["contributions"])),
        ("FOLLOWERS", str(stats["followers"])),
    ]
    metrics = "".join(
        f'<text x="{38 + i * 165}" y="213" class="label">{esc(label)}</text>'
        f'<text x="{38 + i * 165}" y="239" class="metric">{esc(value)}</text>'
        for i, (label, value) in enumerate(labels)
    )
    dots = []
    for row in range(-10, 11):
        for col in range(-10, 11):
            x, y = col / 10, row / 10
            if x * x + y * y > 0.94:
                continue
            land = ((x + 0.32) ** 2 / 0.20 + (y + 0.04) ** 2 / 0.55 < 1
                    or (x - 0.16) ** 2 / 0.18 + (y - 0.35) ** 2 / 0.27 < 1
                    or (x - 0.50) ** 2 / 0.12 + (y + 0.12) ** 2 / 0.22 < 1)
            if land:
                color = "#e8b866" if (row * 3 + col * 7) % 4 == 0 else "#7095c8"
                dots.append(f'<rect x="{568 + col * 7}" y="{106 + row * 7}" width="3" height="3" fill="{color}" opacity=".8"/>')
    globe = "".join(dots)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 270" role="img" aria-labelledby="title desc">
<title id="title">{name} — live GitHub profile</title><desc id="desc">Live profile statistics, technologies, and Delhi weather.</desc>
<defs><linearGradient id="bg" x2="1" y2="1"><stop stop-color="#08101e"/><stop offset="1" stop-color="#121b2a"/></linearGradient><pattern id="grid" width="18" height="18" patternUnits="userSpaceOnUse"><path d="M18 0H0V18" fill="none" stroke="#1c2a3d" stroke-width=".6"/></pattern></defs><style>.label{{fill:#8ea2c3;font-family:monospace;font-size:8px;letter-spacing:1px}}.metric{{fill:#f1f5fb;font-family:monospace;font-size:20px;font-weight:bold}}</style>
<rect x="1" y="1" width="718" height="268" rx="18" fill="url(#bg)" stroke="#21324a"/><rect x="2" y="2" width="716" height="266" rx="17" fill="url(#grid)" opacity=".48"/>
<text x="28" y="31" class="label" fill="#8ea2c3" font-family="monospace" font-size="8" letter-spacing="2">GITHUB / LIVING PROFILE</text><text x="691" y="31" text-anchor="end" fill="#8ea2c3" font-family="monospace" font-size="8">@{esc(profile['login'])}</text>
<text x="29" y="77" fill="#5b9df5" font-family="monospace" font-size="9" letter-spacing="3">HELLO, WORLD. I'M</text><text x="29" y="124" fill="#f1f5fb" font-family="monospace" font-size="31" font-weight="bold">{name}</text>
<text x="31" y="157" fill="#d5deeb" font-family="monospace" font-size="11">{language_line}</text><text x="31" y="180" fill="#8ea2c3" font-family="monospace" font-size="9">{location} · {weather}</text>
<circle cx="568" cy="106" r="78" fill="none" stroke="#466291" stroke-width="1" opacity=".75"/><circle cx="568" cy="106" r="84" fill="none" stroke="#202f48" stroke-width="1"/>{globe}
<path d="M28 193H692" stroke="#2b3a51"/>{metrics}<text x="692" y="257" text-anchor="end" fill="#65758e" font-family="monospace" font-size="8">UPDATED FROM GITHUB API</text>
</svg>'''


def svg_heatmap(calendar: dict):
    weeks = calendar.get("weeks", [])[-53:]
    cell, gap, left, top = 10, 3, 42, 30
    width = left + len(weeks) * (cell + gap) + 10
    height = 125
    rects = []
    month_labels = []
    for wi, week in enumerate(weeks):
        for day in week.get("contributionDays", []):
            date_value = dt.date.fromisoformat(day["date"])
            if date_value.day == 1:
                month_labels.append(
                    f'<text x="{left + wi * (cell + gap)}" y="17" fill="#8290a4" font-family="monospace" font-size="8">{date_value.strftime("%b").upper()}</text>'
                )
            count = int(day["contributionCount"])
            level = 0 if count == 0 else min(4, 1 + count // 3)
            color = ["#1b2431", "#0e4429", "#006d32", "#26a641", "#39d353"][level]
            date = html.escape(day["date"], quote=True)
            weekday = (date_value.weekday() + 1) % 7
            rects.append(f'<rect x="{left + wi * (cell + gap)}" y="{top + weekday * (cell + gap)}" width="{cell}" height="{cell}" rx="2" fill="{color}"><title>{date}: {count} contributions</title></rect>')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title"><title id="title">GitHub contribution activity this year</title><rect width="100%" height="100%" rx="12" fill="#101722"/>{''.join(month_labels)}{''.join(rects)}<text x="{left}" y="{height - 7}" fill="#8290a4" font-family="monospace" font-size="8">LESS</text><text x="{width - 72}" y="{height - 7}" fill="#8290a4" font-family="monospace" font-size="8">MORE ▪ ▪ ▪ ▪</text></svg>'''


def render_live_section(profile: dict, repos: list, latest_commits: list, contributions: dict, weather: str, year: int):
    calendar = contributions["contributionCalendar"]
    current, best = streaks(calendar, year)
    stars = sum(int(repo.get("stargazers_count", 0)) for repo in repos)
    public_repos = [r for r in repos if r["name"].lower() != LOGIN.lower()]
    projects = sorted(public_repos, key=lambda r: (r.get("stargazers_count", 0), r.get("updated_at", "")), reverse=True)[:4]
    languages = list(dict.fromkeys(r.get("language") for r in projects if r.get("language")))
    stats = {
        "repos": len(repos), "stars": stars, "contributions": calendar["totalContributions"],
        "followers": profile["followers"]["totalCount"],
    }
    header = svg_header(profile, stats, weather, languages)
    (ROOT / "assets").mkdir(exist_ok=True)
    (ROOT / "assets/profile-dashboard.svg").write_text(header + "\n", encoding="utf-8")
    (ROOT / "assets/contribution-heatmap.svg").write_text(svg_heatmap(calendar) + "\n", encoding="utf-8")

    project_rows = []
    for index in range(0, len(projects), 2):
        cells = []
        for repo in projects[index:index + 2]:
            title = html.escape(repo["name"])
            description = html.escape((repo.get("description") or "An open-source project.")[:115])
            language = html.escape(repo.get("language") or "Code")
            cells.append(f'<td width="50%" valign="top"><a href="{html.escape(repo["html_url"], quote=True)}"><strong>{title}</strong></a><br/><sub>{description}</sub><br/><sub>★ {repo.get("stargazers_count", 0)} · {language}</sub></td>')
        if len(cells) == 1:
            cells.append("<td width=\"50%\"></td>")
        project_rows.append("<tr>" + "".join(cells) + "</tr>")
    if not project_rows:
        project_rows.append('<tr><td>No public repositories found.</td></tr>')

    latest = []
    for _, repo, item, details in latest_commits:
        sha = item.get("sha", "")
        message = " ".join((details.get("message") or "Commit").split())
        latest.append(f'- [`{html.escape(sha[:7])}`]({html.escape(item.get("html_url", ""), quote=True)}) **{html.escape(repo["name"])}** — {html.escape(message[:100])}')
    if not latest:
        latest = ["- No recent public commits were returned by GitHub."]
    current_label = f"{current} day" + ("" if current == 1 else "s")
    best_label = f"{best} day" + ("" if best == 1 else "s")

    return f'''{START}
<div align="center">
  <img src="assets/profile-dashboard.svg" width="100%" alt="Live pixel-art GitHub profile dashboard" />
  <p><sub>Public GitHub activity, repository data, contribution history, and live Delhi weather — refreshed daily.</sub></p>
</div>

<table>
  <tr><th>PUBLIC COMMITS · {year}</th><th>PUBLIC PULL REQUESTS · {year}</th><th>STARS</th><th>PUBLIC BEST STREAK · {year}</th></tr>
  <tr><td align="center"><strong>{contributions['totalCommitContributions']}</strong></td><td align="center"><strong>{contributions['totalPullRequestContributions']}</strong></td><td align="center"><strong>{stars}</strong></td><td align="center"><strong>{best_label}</strong></td></tr>
</table>

### ▸ PROJECTS FROM GITHUB
<table>{''.join(project_rows)}</table>

### ▸ PUBLIC ACTIVITY · {year}
<img src="assets/contribution-heatmap.svg" width="100%" alt="GitHub contribution activity heatmap for {year}" />

**Current streak:** {current_label} · **Public contributions this year:** {calendar['totalContributions']}

### ▸ LATEST PUBLIC COMMITS
{chr(10).join(latest)}
{END}'''


def main():
    token = os.environ.get("GH_PROFILE_TOKEN")
    if not token:
        raise RuntimeError("GH_PROFILE_TOKEN is required; add a PAT with read:user access as a repository Actions secret.")
    now = dt.datetime.now(dt.timezone.utc)
    year = now.year
    year_start = f"{year}-01-01T00:00:00Z"
    profile = get_profile(token, year_start, now.isoformat().replace("+00:00", "Z"))
    repos = get_public_repositories(token)
    latest_commits = get_latest_commits(token, repos)
    weather = get_weather()
    contribution_data = profile["contributionsCollection"]
    live = render_live_section(profile, repos, latest_commits, contribution_data, weather, year)
    original = README.read_text(encoding="utf-8")
    if original.count(START) != 1 or original.count(END) != 1:
        raise RuntimeError("README must contain exactly one LIVE_PROFILE start/end marker pair.")
    start = original.index(START)
    end = original.index(END) + len(END)
    if end <= start:
        raise RuntimeError("README live-profile markers are out of order.")
    README.write_text(original[:start] + live + original[end:], encoding="utf-8")
    print(f"Updated dashboard: {len(repos)} public repositories, {contribution_data['contributionCalendar']['totalContributions']} contributions in {year}.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, RuntimeError) as exc:
        print(f"Profile README update failed: {exc}", file=sys.stderr)
        sys.exit(1)
