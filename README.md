# Krillion Daily Dive Dataset

[![License: CC BY 4.0](https://img.shields.io/badge/License-CC_BY_4.0-lightgrey.svg)](LICENSE)
![Dives](https://img.shields.io/badge/dives-70%2B-blue)
![Accepted answers](https://img.shields.io/badge/accepted_answers-100k%2B-green)
![Updated](https://img.shields.io/badge/updated-daily-orange)

Every **Krillion** daily trivia dive — prompts and rarity-tiered answers — as clean,
structured open data. **Updated daily by an automated pipeline.**

**Krillion** is a free daily trivia game, the "daily trivia dive": 7 open prompts
a day, where the **rarest valid answer scores the most** — from Plankton (10 points)
up to One in a Krillion (100 points) ([how it works](https://krillionhq.com/how-to-play/)).
This repository redistributes the publicly released answer sheets as machine-readable
data: every dive since day one (#1 on 2026-07-16), every prompt, and a sample of
every accepted answer grouped by its official rarity tier.

> 🎮 **New to the game?** The companion guide — daily answers, scoring explainers
> and the full searchable archive — lives at **[krillionhq.com](https://krillionhq.com/)**:
> today's [answers](https://krillionhq.com/answers/), the
> [full dive archive](https://krillionhq.com/archive/), and
> [how to play](https://krillionhq.com/how-to-play/).

## Files

| File | Description |
|---|---|
| `data/krillion_dives.json` | Canonical dataset. One object per dive, newest first. |
| `data/krillion_answers.csv` | Flattened view: one row per sampled answer. |

## Data dictionary

**`krillion_dives.json`** — `Dive[]` (newest first):

```jsonc
{
  "n": 70,                    // official dive number (#1 = 2026-07-16)
  "date": "2026-09-23",       // US Eastern day the dive went live
  "prompts": [                // exactly 7 per dive
    {
      "q": "Name a way to prepare eggs",   // prompt text, qualifiers included
      "accepted": 259,                     // accepted answers on the official sheet
      "tiers": [                           // ordered rarest first
        {
          "name": "One in a Krillion",     // tier name (see scoring table below)
          "count": 2,                      // answers in this tier on the official sheet
          "picks": ["Haminados", "Khai luk khoei"]  // up to 10 sample picks
        }
      ]
    }
  ]
}
```

**`krillion_answers.csv`** — columns: `dive_number, date, prompt_number, prompt,
accepted_answers, tier, points, answer`.

**Scoring tiers:** Plankton 10 · Too Clever 15 · Schooler 30 · Rare 60 ·
Deep cut 85 · One in a Krillion 100. Every point sinks the dive 10 metres.

## Quickstart

```bash
# all "One in a Krillion" answers from the latest dive (jq)
jq '.[0].prompts[] | {q, gem: [.tiers[] | select(.name == "One in a Krillion") | .picks][]}' \
  data/krillion_dives.json

# average accepted answers per prompt, by month (python)
python3 - <<'PY'
import json, collections
dives = json.load(open("data/krillion_dives.json"))
by_month = collections.defaultdict(list)
for d in dives:
    for p in d["prompts"]:
        if p["accepted"]:
            by_month[d["date"][:7]].append(p["accepted"])
for m, v in sorted(by_month.items()):
    print(m, round(sum(v) / len(v), 1))
PY
```

## Daily updates

The scheduled GitHub Action runs `scripts/update.py` daily. By default it fetches
prompts from the official site at <https://krillion.io/api/today> and answer sheets
from the same read-only server action used when you expand a prompt on the daily
results screen. No archive purchase, account, or simulated game submission is required
by the current daily answer action.

```bash
python scripts/update.py                       # today's official prompts and answers
python scripts/update.py --prompts-only        # public prompt history only
python scripts/update.py --source mirror       # historical mirror, incremental
python scripts/update.py --source mirror --force # repair cached mirror records
python -m unittest discover -s tests -v
```

Official runs fetch all seven prompts and answer sheets, validate the scores and
counts, then replace today's record and regenerate the CSV. Other dates are
retained. The full lists determine exact totals; each tier still stores at most
10 sample answers. A failed fetch or a daily reset during collection aborts before
either answer data file is written.

The daily action identifier is discovered from the current public client scripts,
so it is not tied to one deployment. This is an undocumented interface and may
change. If the site changes its response format or restricts access, the update
fails instead of silently writing empty records. `--prompts-only` saves an accumulating
history to `data/krillion_prompts.json`, separate from the answer dataset.

The official mode collects today's dive only. It does not backfill past days from
the paid archive. The optional mirror uses <https://krilliongame.com/krillion-answers/>;
its coverage depends on which dates that site publishes. December 1?3 were
backfilled from the public rosters at <https://krilliongame.net/archive/> with
exact prompt text from the original mirror. The dated source URLs and roster
counts are recorded in `data/krillion_backfill_sources.json`. To reproduce:

```bash
python scripts/backfill.py 2026-12-01 2026-12-02 2026-12-03
```

The backfill validates all seven rosters, answer scores, total counts and tier
counts before writing. Historical snapshots can differ from other captures if
the official list changed during a dive.

Review local changes with `git diff --stat` and `git diff -- data/krillion_dives.json`
before committing.

## Coverage & scope

- Dives **#1 (2026-07-16) → present**, one row set per day.
- Each tier keeps **up to 10 sample answers** plus the exact tier count; the
  complete per-dive answer sheets are published by the game itself.
- Acceptance and tier placement reflect the official sheet as published.
- English-language dataset (the game's prompts are English).

## Source & methodology

New daily records come directly from the official daily results answer sheets.
Earlier records were collected from a public mirror. Both sources preserve prompt
qualifiers and official tier placement. The official importer validates all seven
prompt lists and answer scores and computes totals from the full answer lists.
Historical mirror records may require a forced refetch to repair older parser errors.

## License & citation

Released under [CC BY 4.0](LICENSE). Krillion the game is made by its solo
developer (play at the official site) — this is an independent, non-affiliated
dataset built for players and researchers, maintained by
[KrillionHQ](https://krillionhq.com/).

**Cite as:**

> KrillionHQ (2026). *Krillion Daily Dive Dataset* — prompts and rarity-tiered
> answers for every Krillion daily dive. https://github.com/StruggleYang/krillion-dataset
