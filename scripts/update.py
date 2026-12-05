#!/usr/bin/env python3
"""Update the Krillion Daily Dive dataset.

Fetches today's official prompts and daily results answer sheets into the JSON
and CSV dataset. The optional mirror source supports historical answer sheets.

Usage:
    python scripts/update.py                         # official daily answers
    python scripts/update.py --prompts-only          # official prompt history
    python scripts/update.py --source mirror --force # repair mirror records
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import html
import re
import sys
import time
import urllib.request
import urllib.error
from urllib.parse import urljoin
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
JSON_PATH = DATA / "krillion_dives.json"
CSV_PATH = DATA / "krillion_answers.csv"
FIRST_DATE = date(2026, 7, 16)  # dive #1
UA = {"User-Agent": "Mozilla/5.0 (krillion-dataset updater)"}
POINTS = {"One in a Krillion": 100, "Deep cut": 85, "Rare": 60,
          "Schooler": 30, "Too Clever": 15, "Plankton": 10}
MAX_PICKS = 10  # sample size kept per tier; the official sheet is complete
OFFICIAL = "https://krillion.io"
TIER_NAMES = dict(zip(
    ("krillion", "deepcut", "rare", "schooler", "tooclever", "plankton"), POINTS))


def discover_daily_action() -> str:
    """Discover the deployment-specific action ID from the public daily client."""
    homepage = fetch(OFFICIAL + "/")
    scripts = list(dict.fromkeys(re.findall(r'<script\b[^>]*src="([^"]+)"', homepage)))
    scripts = [urljoin(OFFICIAL, html.unescape(path)) for path in scripts
               if path.startswith("/_next/static/")]
    pattern = re.compile(
        r'createServerReference\)\("([a-f0-9]{40,})"[^()]{0,300}?"renderDailyAnswerRound"\)')
    with ThreadPoolExecutor(max_workers=4) as pool:
        for source in pool.map(fetch, scripts):
            match = pattern.search(source)
            if match:
                return match.group(1)
    raise ValueError("Official daily answer action not found; site may have changed")


def parse_daily_answers(raw: bytes) -> list:
    """Read JSON and length-prefixed text records from the daily React stream."""
    records = {}
    pos = 0
    while pos < len(raw):
        colon = raw.find(b":", pos)
        if colon < 0:
            break
        key = raw[pos:colon].decode("ascii")
        pos = colon + 1
        if raw[pos:pos + 1] == b"T":
            comma = raw.index(b",", pos)
            size = int(raw[pos + 1:comma], 16)
            pos = comma + 1
            records[key] = raw[pos:pos + size].decode("utf-8")
            pos += size
        else:
            end = raw.find(b"\n", pos)
            if end < 0:
                end = len(raw)
            value = raw[pos:end]
            pos = end + 1
            if value[:1] in (b"[", b"{", b'"') or value == b"null":
                records[key] = json.loads(value)

    def resolve(value, seen=()):
        if isinstance(value, str):
            if value == "$undefined":
                return None
            if value.startswith("$$"):
                return value[1:]
            if re.fullmatch(r"\$[a-f0-9]+", value):
                key = value[1:]
                if key in seen or key not in records:
                    raise ValueError("Unresolved daily answer stream reference")
                return resolve(records[key], seen + (key,))
        if isinstance(value, list):
            return [resolve(item, seen) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item, seen) for key, item in value.items()}
        return value

    # The server action result is referenced by the response's `a` field.
    root = records.get("0", {})
    reference = root.get("a", "") if isinstance(root, dict) else ""
    result_key = reference.removeprefix("$@")
    result = resolve(records.get(result_key))
    if isinstance(result, list) and len(result) == 4 and isinstance(result[3], dict):
        answers = result[3].get("answers")
        if isinstance(answers, list) and answers:
            return answers
    raise ValueError("Official daily answer sheet unavailable or response format changed")


def fetch_daily_answers(action: str, iso: str, prompt_id: str) -> list:
    request = urllib.request.Request(
        OFFICIAL + "/", data=json.dumps([iso, prompt_id, None, "web"]).encode("utf-8"),
        headers={**UA, "Next-Action": action, "Accept": "text/x-component",
                 "Content-Type": "text/plain;charset=UTF-8", "Origin": OFFICIAL})
    with urllib.request.urlopen(request, timeout=30) as response:
        return parse_daily_answers(response.read())


def official_prompt(q: str, answers: list) -> dict:
    grouped = {tier: [] for tier in TIER_NAMES}
    for answer in answers:
        tier = answer.get("tier")
        pick = answer.get("displayAnswer") or answer.get("answer")
        if tier not in grouped or not isinstance(pick, str) or not pick.strip():
            raise ValueError("Invalid official answer or unknown tier")
        if answer.get("score") != POINTS[TIER_NAMES[tier]]:
            raise ValueError("Unexpected official answer score")
        grouped[tier].append(pick)
    if not answers:
        raise ValueError("Empty official answer list")
    return {"q": q, "accepted": len(answers), "tiers": [
        {"name": TIER_NAMES[tier], "count": len(picks), "picks": picks[:MAX_PICKS]}
        for tier, picks in grouped.items() if picks]}


def official_json(path: str) -> dict:
    request = urllib.request.Request(OFFICIAL + path, headers=UA)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Official endpoint {path} returned HTTP {exc.code}") from None


def update_official(prompts_only=False) -> None:
    """Keep a history of public daily prompts, separate from answer sheets."""
    today = official_json("/api/today")
    today_date = date.fromisoformat(today["date"])
    day_number = (today_date - FIRST_DATE).days + 1
    prompts = today.get("prompts")
    if today.get("dayNumber") != day_number or not isinstance(prompts, list) or len(prompts) != 7:
        raise ValueError("Unexpected official daily metadata; leaving data unchanged")
    ids = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            raise ValueError("Invalid official prompt; leaving data unchanged")
        if not isinstance(prompt.get("id"), str) or not prompt["id"].strip():
            raise ValueError("Missing official prompt ID; leaving data unchanged")
        if not isinstance(prompt.get("text"), str) or not prompt["text"].strip():
            raise ValueError("Missing official prompt text; leaving data unchanged")
        ids.append(prompt["id"])
    if len(set(ids)) != 7:
        raise ValueError("Duplicate official prompt IDs; leaving data unchanged")
    if not prompts_only:
        action = discover_daily_action()
        parsed = []
        for prompt in prompts:
            answers = fetch_daily_answers(action, today["date"], prompt["id"])
            parsed.append(official_prompt(prompt["text"], answers))
            print(f"  + {prompt['id']}: {len(answers)} accepted answers")
            time.sleep(1)
        # Refuse to mix prompts and answers from different days during reset.
        current = official_json("/api/today")
        if current.get("date") != today["date"] or current.get("prompts") != prompts:
            raise ValueError("Official daily puzzle changed during fetch; rerun the updater")
        existing = json.loads(JSON_PATH.read_text(encoding="utf-8")) if JSON_PATH.exists() else []
        by_date = {d["date"]: d for d in existing}
        by_date[today["date"]] = {"n": day_number, "date": today["date"], "prompts": parsed}
        merged = sorted(by_date.values(), key=lambda d: d["date"], reverse=True)
        DATA.mkdir(exist_ok=True)
        JSON_PATH.write_text(json.dumps(merged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        write_csv(merged)
        print(f"Official dive #{day_number} ({today['date']}): updated {JSON_PATH.name} and {CSV_PATH.name}")
        return
    record = {key: today[key] for key in ("date", "dayNumber", "prompts")}
    record["source"] = OFFICIAL + "/api/today"
    path = DATA / "krillion_prompts.json"
    existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    by_date = {d["date"]: d for d in existing}
    by_date[today["date"]] = record
    merged = sorted(by_date.values(), key=lambda d: d["date"], reverse=True)
    content = json.dumps(merged, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == content:
        print(f"Official dive #{day_number} ({today['date']}): prompts already up to date")
        return
    DATA.mkdir(exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
    print(f"Official dive #{day_number} ({today['date']}): seven prompts -> {path.name} ({len(merged)} days)")


def fetch(url: str) -> str:
    import subprocess
    r = subprocess.run(["curl", "-fsSL", "--max-time", "25", "-A", UA["User-Agent"], url],
                       capture_output=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(f"curl exit {r.returncode} for {url}")
    return r.stdout.decode()


def strip_tags(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse_page(html: str, iso: str) -> dict:
    blocks = re.split(r'<h2>\s*<span class="answer-num">', html)[1:]
    if not blocks:
        raise ValueError("no prompt blocks found")
    prompts = []
    for block in blocks:
        head, _, rest = block.partition("</h2>")
        q = re.sub(r"^\s*\d+\.\s*", "", strip_tags(head))
        cut = re.split(r"About this data|Challenge a friend", rest)[0]
        text = strip_tags(cut)
        am = re.search(r"([\d,]+)\s+(?:valid answers|answer records)", text)
        accepted = int(am.group(1).replace(",", "")) if am else None
        tiers = []
        # Keep element boundaries: flattening the whole tier loses its last
        # answer because there is no trailing whitespace after the final score.
        matches = list(re.finditer(
            r'<h3\b[^>]*>\s*(One in a Krillion|Deep cut|Rare|Schooler|Too Clever|Plankton)'
            r'\s*<span\b[^>]*>\(([\d,]+)\)</span>\s*</h3>', cut))
        for i, m in enumerate(matches):
            name, count = m.group(1), int(m.group(2).replace(",", ""))
            seg = cut[m.end(): matches[i + 1].start() if i + 1 < len(matches) else len(cut)]
            answer_list = re.search(r'<ul\b[^>]*>(.*?)</ul>', seg, re.S)
            if not answer_list:
                raise ValueError(f"{iso}: missing answer list for {name}")
            items = re.findall(r'<li\b[^>]*>(.*?)</li>', answer_list.group(1), re.S)
            if len(items) != count:
                raise ValueError(f"{iso}: {name} declares {count} answers, found {len(items)}")
            picks = []
            for item in items[:MAX_PICKS]:
                score = re.search(r'<span\b[^>]*class="score"[^>]*>\s*(\d+)\s*</span>', item)
                if not score or int(score.group(1)) != POINTS[name]:
                    raise ValueError(f"{iso}: missing or unexpected score for {name}")
                picks.append(strip_tags(item[:score.start()] + item[score.end():]))
            tiers.append({"name": name, "count": count, "picks": picks})
        if not tiers or accepted is None:
            raise ValueError(f"{iso}: missing answer totals or tiers")
        prompts.append({"q": q, "accepted": accepted, "tiers": tiers})
    if len(prompts) != 7:
        raise ValueError(f"{iso}: {len(prompts)} prompts (expected 7)")
    n = (date.fromisoformat(iso) - FIRST_DATE).days + 1
    return {"n": n, "date": iso, "prompts": prompts}


def write_csv(dives: list) -> None:
    with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["dive_number", "date", "prompt_number", "prompt",
                    "accepted_answers", "tier", "points", "answer"])
        for d in dives:
            for i, p in enumerate(d["prompts"], 1):
                for t in p["tiers"]:
                    for ans in t["picks"]:
                        w.writerow([d["n"], d["date"], i, p["q"],
                                    p["accepted"], t["name"],
                                    POINTS.get(t["name"], ""), ans])


def update_mirror() -> None:
    force = "--force" in sys.argv
    DATA.mkdir(exist_ok=True)
    existing = json.loads(JSON_PATH.read_text(encoding="utf-8")) if JSON_PATH.exists() else []
    have = {d["date"] for d in existing}

    all_dates = sorted(set(re.findall(
        r"/krillion-answers/(\d{4}-\d{2}-\d{2})/",
        fetch("https://krilliongame.com/krillion-answers/"))))
    if not all_dates:
        raise ValueError("archive contains no dates; leaving existing data unchanged")
    todo = [d for d in all_dates if force or d not in have]
    print(f"archive has {len(all_dates)} dates; {len(have)} cached; fetching {len(todo)}")

    scraped = []
    failed = []
    for iso in todo:
        try:
            dive = parse_page(fetch(f"https://krilliongame.com/krillion-answers/{iso}/"), iso)
            scraped.append(dive)
            print(f"  + {iso} dive #{dive['n']}")
        except Exception as e:  # noqa: BLE001
            failed.append(iso)
            print(f"  x {iso}: {e}", file=sys.stderr)
        time.sleep(1)

    if failed:
        raise RuntimeError(f"{len(failed)} dives failed; leaving existing data unchanged")
    if not scraped:
        print("no new dives")
        return
    by_date = {d["date"]: d for d in existing}
    by_date.update({d["date"]: d for d in scraped})
    merged = sorted(by_date.values(), key=lambda d: d["date"], reverse=True)
    JSON_PATH.write_text(json.dumps(merged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    write_csv(merged)
    total = sum(p["accepted"] or 0 for d in merged for p in d["prompts"])
    print(f"wrote {len(merged)} dives ({total:,} accepted answers) -> {JSON_PATH.name}, {CSV_PATH.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("official", "mirror"), default="official")
    parser.add_argument("--force", action="store_true", help="refetch cached answer sheets (mirror only)")
    parser.add_argument("--prompts-only", action="store_true", help="save public prompts separately without answers")
    args = parser.parse_args()
    if args.source == "mirror":
        if args.prompts_only:
            parser.error("--prompts-only requires --source official")
        update_mirror()
    else:
        update_official(args.prompts_only)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, urllib.error.URLError) as exc:
        print(f"Update failed: {exc}", file=sys.stderr)
        sys.exit(1)
