"""
New York Giants Injury Report Scraper

Collects injury report information from Giants.com
and saves it to data/injury-data.json.

Preserves historical weeks and skips weeks without
published injury report information.
"""

import json
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup


# ----------------------------------------
# CONFIGURATION
# ----------------------------------------

BASE_URL = "https://www.giants.com"
INDEX_PATH = "/team/scraper"

OUT_PATH = Path(__file__).parent / "data" / "injury-data.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; giants-injury-report/1.0)"
}

REQUEST_DELAY_SECONDS = 0.5


# ----------------------------------------
# IMAGE HELPERS
# ----------------------------------------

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

    return (
        src + ".png"
        if re.search(r"/clubs/logos/[A-Z]{2,3}$", src)
        else src
    )


def text(el):
    return el.get_text(strip=True) if el else ""


# ----------------------------------------
# FETCH PAGE
# ----------------------------------------

def fetch_soup(path):
    response = requests.get(
        BASE_URL + path,
        headers=HEADERS,
        timeout=20
    )

    response.raise_for_status()

    return BeautifulSoup(
        response.text,
        "html.parser"
    )


# ----------------------------------------
# DISCOVER AVAILABLE WEEKS
# ----------------------------------------

def discover_weeks(soup):
    select = soup.select_one(".d3-o-dropdown")

    weeks = []
    current_id = None

    if not select:
        return weeks, current_id

    for option in select.select("option"):
        label = text(option).strip()

        # Identify regular-season weeks
        match = re.fullmatch(
            r"WEEK\s+(\d+)",
            label,
            re.IGNORECASE
        )

        if not match:
            continue

        week_number = int(match.group(1))
        week_id = f"REG-{week_number}"

        weeks.append({
            "id": week_id,
            "label": label,
            "path": f"/team/scraper/week/{week_id}"
        })

        if option.has_attr("selected"):
            current_id = week_id

    return weeks, current_id


# ----------------------------------------
# SCRAPE PLAYER INFORMATION
# ----------------------------------------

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
        )
        if logo_img
        else ""
    )

    header_cells = container.select("thead th")

    practice_days = [
        text(th)
        for th in header_cells[3:6]
    ] or ["Day1", "Day2", "Day3"]

    players = []

    for row in container.select("tbody tr"):
        cells = row.find_all("td")

        if "Dallas Cowboys" in club_name:
            print(
                "COWBOYS ROW:",
                [text(cell) for cell in cells],
                flush=True
            )

        if len(cells) < 7:
            continue

        name_link = row.select_one(
            ".d3-o-player-roster__player-name a"
        )

        name_span = row.select_one(
            ".d3-o-player-roster__player-name"
        )

        image = row.select_one(
            'img[alt$="headshot"]'
        )

        player = {
            "name": (
                text(name_link)
                if name_link
                else text(name_span) or "?"
            ),

            "href": (
                name_link.get("href")
                if name_link
                else ""
            ),

            "img": force_crisp_headshot(
                (
                    image.get("data-src")
                    or image.get("src")
                )
                if image
                else ""
            ),

            "position": text(cells[1]),

            "injury": text(cells[2]),

            "practice": [
                text(cells[3]),
                text(cells[4]),
                text(cells[5])
            ],

            "status": text(cells[6])
        }

        players.append(player)

    return {
        "club": club_name,
        "logo": logo_src,
        "practiceDays": practice_days,
        "players": players
    }


# ----------------------------------------
# SCRAPE BOTH TEAMS
# ----------------------------------------

def scrape_teams(soup):
    containers = soup.select(
        ".nfl-o-injury-report__container"
    )

    teams = [
        scrape_container(container)
        for container in containers
    ]

    return [
        team
        for team in teams
        if team["players"]
    ]


# ----------------------------------------
# MAIN SCRAPER
# ----------------------------------------

def main():

    print("Starting Giants injury report scraper...")

    index_soup = fetch_soup(INDEX_PATH)

    weeks, current_id = discover_weeks(index_soup)

    dropdown = index_soup.select_one(".d3-o-dropdown")

    if dropdown:
        print(
            "DROPDOWN HTML:",
            str(dropdown)[:3000],
            flush=True
        )

    # TEMPORARY DIAGNOSTIC
    print(f"Available weeks: {weeks}", flush=True)
    print(f"Selected week: {current_id}", flush=True)
    print(
        f"Dropdown found: {bool(index_soup.select_one('.d3-o-dropdown'))}",
        flush=True
    )
    print(
        f"Injury containers found: {len(index_soup.select('.nfl-o-injury-report__container'))}",
        flush=True
    )

    if not current_id:
        print(
            "Could not determine the currently selected week.",
            file=sys.stderr
        )
        sys.exit(1)
        
    # ------------------------------------
    # LOAD EXISTING DATA
    # ------------------------------------

    cache = {
        "current": None,
        "weeks": {}
    }

    if OUT_PATH.exists():
        try:
            loaded = json.loads(
                OUT_PATH.read_text(encoding="utf-8")
            )

            if (
                isinstance(loaded, dict)
                and isinstance(loaded.get("weeks"), dict)
            ):
                cache = loaded

        except (json.JSONDecodeError, OSError):
            print("Existing JSON could not be read. Starting fresh.")

    # ------------------------------------
    # REMOVE EMPTY CACHED WEEKS
    # ------------------------------------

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

    # ------------------------------------
    # GET CURRENT WEEK
    # ------------------------------------

    current_label = next(
        (
            week["label"]
            for week in weeks
            if week["id"] == current_id
        ),
        current_id
    )

    current_teams = scrape_teams(index_soup)

    if not current_teams:
        print(
            "No injury report containers found for current week.",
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

    # ------------------------------------
    # COLLECT HISTORICAL WEEKS
    # ------------------------------------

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

        except requests.RequestException as error:
            print(
                f"Skipping {week['id']}: {error}",
                file=sys.stderr
            )
            continue

        week_teams = scrape_teams(week_soup)

        # Do not save weeks without injury reports
        if not week_teams:
            print(
                f"Skipping {week['id']}: "
                "No injury data available"
            )
            continue

        cache["weeks"][week["id"]] = {
            "label": week["label"],
            "teams": week_teams
        }

        print(
            f"Backfilled {week['id']}: "
            f"{len(week_teams)} teams"
        )

    # ------------------------------------
    # SAVE JSON
    # ------------------------------------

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
        f"Successfully wrote "
        f"{len(cache['weeks'])} weeks "
        f"to {OUT_PATH}"
    )


# ----------------------------------------
# RUN SCRIPT
# ----------------------------------------

if __name__ == "__main__":
    main()
