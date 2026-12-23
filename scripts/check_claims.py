#!/usr/bin/env python3
"""Check every claim on the page against its source.

python3 scripts/check_claims.py                check only
python3 scripts/check_claims.py --build _site  check, then write the site to publish
"""

import argparse
import json
import re
import shutil
import sys
import urllib.request
from datetime import datetime
from functools import cache
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
PUBLISHED = ["index.html", "style.css", "favicon.svg", "fonts", "images", "Agriculturewebsite"]
PINNED = re.compile(
    r"https://github\.com/(?P<repo>[\w.-]+/[\w.-]+)/blob/(?P<commit>[0-9a-f]{40})/(?P<path>[^?#]+)"
    r"(\?plain=1)?#L(?P<first>\d+)(-L(?P<last>\d+))?"
)


def plain(text: str) -> str:
    """Ignore Markdown emphasis, line wrapping and the difference between straight and curly quotes."""
    text = re.sub(r"[*`]", "", text).replace("’", "'").replace("“", '"').replace("”", '"')
    return " ".join(text.split())


@cache
def fetch(url: str) -> list[str]:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read().decode("utf-8").splitlines()


def problem_with(source: str, quote: str) -> str | None:
    link = PINNED.fullmatch(source)
    if not link:
        return f"not a GitHub link pinned to a commit and line: {source}"
    first, last = int(link["first"]), int(link["last"] or link["first"])
    lines = fetch(f"https://raw.githubusercontent.com/{link['repo']}/{link['commit']}/{link['path']}")
    cited = plain(" ".join(lines[first - 1 : last]))
    missing = [words for words in quote.split(" … ") if plain(words) not in cited]
    return f"{link['path']} line {first} doesn't say {missing[0]!r}" if missing else None


class Page(HTMLParser):
    """The page's text, plus the link and quote shown for each claim."""

    def __init__(self, source: str) -> None:
        super().__init__()
        self.text = ""
        self.marks: dict[str, str] = {}
        self.notes: dict[str, dict[str, str]] = {}
        self.open: list[str] = []
        self.note = ""
        self.feed(source)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {name: value or "" for name, value in attrs}
        self.open.append(tag)
        if claim := attr.get("data-claim"):
            self.marks[claim] = attr["href"]
        elif tag == "li" and "id" in attr:
            self.note = attr["id"]
            self.notes[self.note] = {"link": "", "quote": ""}
        elif tag == "a" and self.note:
            self.notes[self.note]["link"] = attr["href"]

    def handle_endtag(self, tag: str) -> None:
        while self.open and self.open.pop() != tag:
            pass
        if tag == "li":
            self.note = ""

    def handle_data(self, data: str) -> None:
        if "script" in self.open or "style" in self.open:
            return
        self.text += data
        if self.note and "q" in self.open:
            self.notes[self.note]["quote"] += data


def problems(claims: dict[str, dict], page: Page) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {name: [] for name in [*claims, *page.marks, *page.notes]}
    text = plain(page.text)
    for name, issues in found.items():
        if name not in claims:
            issues.append("on the page but not in claims.json")
            continue
        claim = claims[name]
        if plain(claim["says"]) not in text:
            issues.append("the page doesn't say this")
        if page.marks.get(name) != claim["source"]:
            issues.append("no mark on the page links to the source")
        note = page.notes.get(name, {"link": "", "quote": ""})
        if note["link"] != claim["source"] or plain(note["quote"]) != plain(claim["quote"]):
            issues.append("the source note on the page doesn't match claims.json")

        checks = claim.get("also_check", [])
        if claim["source"].startswith("https://github.com/"):
            checks = [claim, *checks]
        if not checks:
            issues.append("nothing to check: add a GitHub source")
        for check in checks:
            if issue := problem_with(check["source"], check.get("quote", claim["says"])):
                issues.append(issue)
    return found


def build(target: Path, ticks: int) -> None:
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    for name in PUBLISHED:
        source = ROOT / name
        copy = shutil.copytree if source.is_dir() else shutil.copy
        copy(source, target / name)
    today = datetime.now(ZoneInfo("Asia/Kolkata"))
    runs = "https://github.com/Dakuaisu/Dakuaisu.github.io/actions/workflows/publish.yml"
    line = (
        f'{ticks} claims on this page, all <a href="{runs}">checked against their sources</a>'
        f" on {today.day} {today:%B %Y}."
    )
    index = target / "index.html"
    html, count = re.subn(r"(?<=<!--checked-->).*?(?=<!--/checked-->)", line, index.read_text("utf-8"), flags=re.S)
    if count != 1:
        sys.exit("index.html needs one <!--checked-->…<!--/checked--> line")
    index.write_text(html, "utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, metavar="DIR")
    target = parser.parse_args().build

    claims = json.loads((ROOT / "claims.json").read_text("utf-8"))
    found = problems(claims, Page((ROOT / "index.html").read_text("utf-8")))
    for name, issues in found.items():
        print(f"{'FAIL' if issues else 'ok':5}{name}", *issues, sep="\n       " if issues else "")
    if any(found.values()):
        sys.exit("Not published: fix the claims above.")

    if target:
        build(target, sum(claim.get("proven", True) for claim in claims.values()))


if __name__ == "__main__":
    main()
