#!/usr/bin/env python3
"""Backfill explicit dates from public archived answer rosters.

Usage: python scripts/backfill.py 2026-12-01 2026-12-02 2026-12-03
"""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
from html.parser import HTMLParser
import json
import re
import time
from urllib.parse import urljoin

import update


ARCHIVE = "https://krilliongame.net"
PROMPTS = "https://krilliongame.com"


class RosterIndex(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rosters = []
        self.tier_counts = {}
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section" and attrs.get("data-answer-src"):
            self.current = attrs["id"]
            self.tier_counts[self.current] = {}
            self.rosters.append((attrs["id"], attrs["data-answer-src"],
                                 int(attrs["data-answer-count"])))
        if tag == "details" and attrs.get("data-roster-count") and self.current:
            self.tier_counts[self.current][attrs["data-tier"]] = int(attrs["data-roster-count"])


def archived_dive(iso):
    day = date.fromisoformat(iso)
    if day < update.FIRST_DATE:
        raise ValueError("Date precedes dive #1")
    prompt_url = f"{PROMPTS}/krillion-answers/{iso}/"
    archive_url = f"{ARCHIVE}/archive/{iso}/"
    prompt_html = update.fetch(prompt_url)
    prompts = re.findall(r'<li\b[^>]*id="(prompt-p[1-7])"[^>]*>(.*?)<details\b',
                         prompt_html, re.S)
    if [key for key, _ in prompts] != [f"prompt-p{i}" for i in range(1, 8)]:
        raise ValueError(f"{iso}: expected seven dated prompt texts")
    index = RosterIndex()
    index.feed(update.fetch(archive_url))
    if [key for key, _, _ in index.rosters] != [f"p{i}" for i in range(1, 8)]:
        raise ValueError(f"{iso}: expected seven archived answer rosters")
    parsed, sources = [], []
    for (_, text), (key, path, count) in zip(prompts, index.rosters):
        if not path.startswith("/answer-rosters/") or not path.endswith(".json"):
            raise ValueError("Unexpected archive roster path")
        url = urljoin(ARCHIVE, path)
        payload = json.loads(update.fetch(url))
        rows = payload["answers"]
        if len(rows) != count or any(not isinstance(row, list) or len(row) != 3 for row in rows):
            raise ValueError(f"{iso} {key}: roster count or format mismatch")
        answers = [{"answer": answer, "tier": tier, "score": score}
                   for answer, tier, score in rows]
        if dict(Counter(answer["tier"] for answer in answers)) != index.tier_counts[key]:
            raise ValueError(f"{iso} {key}: tier counts disagree with the archived page")
        prompt = update.official_prompt(update.strip_tags(text), answers)
        parsed.append(prompt)
        sources.append({"prompt_id": key, "roster_url": url, "accepted": count})
        print(f"  + {iso} {key}: {count:,} answers", flush=True)
        time.sleep(1)
    dive = {"n": (day - update.FIRST_DATE).days + 1, "date": iso, "prompts": parsed}
    provenance = {"date": iso, "prompt_source": prompt_url, "archive_source": archive_url,
                  "retrieved_at": datetime.now(timezone.utc).isoformat(), "rosters": sources}
    return dive, provenance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dates", nargs="+", type=lambda value: date.fromisoformat(value).isoformat())
    args = parser.parse_args()
    # Fetch and validate the entire requested batch before changing the dataset.
    fetched = [archived_dive(iso) for iso in sorted(set(args.dates))]
    existing = json.loads(update.JSON_PATH.read_text(encoding="utf-8")) if update.JSON_PATH.exists() else []
    by_date = {d["date"]: d for d in existing}
    by_date.update({d["date"]: d for d, _ in fetched})
    merged = sorted(by_date.values(), key=lambda d: d["date"], reverse=True)
    source_path = update.DATA / "krillion_backfill_sources.json"
    sources = json.loads(source_path.read_text(encoding="utf-8")) if source_path.exists() else []
    source_dates = {s["date"]: s for s in sources}
    source_dates.update({s["date"]: s for _, s in fetched})
    update.DATA.mkdir(exist_ok=True)
    update.JSON_PATH.write_text(json.dumps(merged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    update.write_csv(merged)
    source_path.write_text(json.dumps(sorted(source_dates.values(), key=lambda s: s["date"]), indent=2) + "\n",
                           encoding="utf-8")
    print(f"Backfilled {len(fetched)} dives; dataset now contains {len(merged)} dives")


if __name__ == "__main__":
    main()
