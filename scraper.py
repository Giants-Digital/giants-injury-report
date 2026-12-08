"""
Scrapes the New York Giants injury report and saves
the results to data/injury-data.json.
"""

import json
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.giants.com"
INDEX_PATH = "/team/injury-report/"
OUT_PATH = Path(__file__).parent / "data" / "injury-data.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; giants-injury-report/1.0)"
}

REQUEST_DELAY_SECONDS = 0.5


def force_crisp_headshot(src):
    if not src:
        return src

    return re.sub(
        r"/upload/.*?/f_auto/",
        "/upload/c_fill,g_face,h_200,w_200/f_auto/",
        src
    )


def force_png_logo(src):
    if not src:
        return src

    return src + ".png" if re.search(
        r"/clubs/logos/[A-Z]{2,3}$", src
    ) else src


def text(el):
    return el.get_text(strip=True) if el else ""


def fetch_soup(path):
    resp = requests.get(
        BASE_URL + path,
        headers=HEADERS,
        timeout=20
    )

    resp.raise_for_status()

    return BeautifulSoup(resp.text, "html.parser")


def discover_weeks(soup):
    select = soup.select_one(".d3-o-dropdown")

    weeks = []
    current_id = None

    if not select:
        return weeks, current_id

    for opt in select.select("option"):
        value = opt.get("value") or ""

        m = re.search(
            r"/week/([A-Za-z]+-\d+)",
            value
        )

        if not m:
            continue

        week_id = m.group(1).upper()

        weeks.append({
            "id": week_id,
            "label": text(opt),
            "path": value
        })

        if opt.has_attr("selected"):
            current_id = week_id

    return weeks, current_id


def scrape_container(container):
    club_name = text(
        container.select_one(
            ".nfl-o-injury-report__club-name"
        )
    )

    logo_img = container.select_one(
        ".nfl-o-injury-report__club-logo img"
    )

    logo_src = force_png_logo(
        (
            logo_img.get("data-src")
            or logo_img.get("src")
        ) if logo_img else ""
    )

    header_cells = container.select("thead th")

    practice_days = [
        text(th) for th in header_cells[3:6]
    ] or ["Day1", "Day2", "Day3"]

    players = []

    for row in container.select("tbody tr"):
        tds = row.find_all("td")

        if len(tds) < 7:
            continue

        name_link = row.select_one(
            ".d3-o-player-roster__player-name a"
        )

        name_span = row.select_one(
            ".d3-o-player-roster__player-name"
        )

        img = row.select_one(
            'img[alt$="headshot"]'
        )

        players.append({
            "name": (
                text(name_link)
                if name_link
                else text(name_span) or "?"
            ),

            "href": (
                name_link.get("href")
                if name_link else ""
            ),

            "img": force_crisp_headshot(
                (
                    img.get("data-src")
                    or img.get("src")
                ) if img else ""
            ),

            "position": text(tds[1]),
            "injury": text(tds[2]),

            "practice": [
                text(tds[3]),
                text(tds[4]),
                text(tds[5])
            ],

            "status": text(tds[6])
        })

    return {
        "club": club_name,
        "logo": logo_src,
        "practiceDays": practice_days,
        "players": players
    }


def scrape_teams(soup):
    containers = soup.select(
        ".nfl-o-injury-report__container"
    )

    teams = [
        scrape_container(c)
        for c in containers
    ]

    return [
        t for t in teams
        if t["players"]
    ]


def main():
    index_soup = fetch_soup(INDEX_PATH)

    weeks, current_id = discover_weeks(index_soup)

    if not current_id:
        print(
            "Could not determine the currently selected week.",
            file=sys.stderr
        )
        sys.exit(1)

    cache = {
        "current": None,
        "weeks": {}
    }

    if OUT_PATH.exists():
        try:
            loaded = json.loads(
                OUT_PATH.read_text()
            )

            if (
                isinstance(loaded, dict)
                and isinstance(loaded.get("weeks"), dict)
            ):
                cache = loaded

        except (json.JSONDecodeError, OSError):
            pass
# Remove previously cached weeks with no injury data
cache["weeks"] = {
    week_id: week_data
    for week_id, week_data in cache["weeks"].items()
    if isinstance(week_data, dict)
    and isinstance(week_data.get("teams"), list)
    and any(
        isinstance(team, dict)
        and isinstance(team.get("players"), list)
        and team["players"]
        for team in week_data["teams"]
    )
}
    current_label = next(
        (
            w["label"]
            for w in weeks
            if w["id"] == current_id
        ),
        current_id
    )

    current_teams = scrape_teams(index_soup)

    if not current_teams:
        print(
            "No injury report containers found.",
            file=sys.stderr
        )
        sys.exit(1)

    cache["current"] = current_id

    cache["weeks"][current_id] = {
        "label": current_label,
        "teams": current_teams
    }

    print(
        f"Scraped current week {current_id}: "
        f"{len(current_teams)} teams"
    )

    for week in weeks:
        if (
            week["id"] == current_id
            or week["id"] in cache["weeks"]
        ):
            continue

        time.sleep(REQUEST_DELAY_SECONDS)

        try:
            week_soup = fetch_soup(
                week["path"]
            )

        except requests.RequestException as e:
            print(
                f"Skipping {week['id']}: {e}",
                file=sys.stderr
            )
            continue

        week_teams = scrape_teams(week_soup)

if not week_teams:
    print(f"Skipping {week['id']}: No injury data available")
    continue

cache["weeks"][week["id"]] = {
    "label": week["label"],
    "teams": week_teams
}

        print(
            f"Backfilled {week['id']}: "
            f"{len(week_teams)} teams"
        )

    OUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    OUT_PATH.write_text(
        json.dumps(
            cache,
            separators=(",", ":")
        ),
        encoding="utf-8"
    )

    print(
        f"Wrote {len(cache['weeks'])} weeks "
        f"to {OUT_PATH}"
    )


if __name__ == "__main__":
    main()
