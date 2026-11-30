# CanaryChat

CanaryChat finds out which third-party AI tools leak what people type into them.
"CanaryChat" is a working name. Status: planning. Built so far: the database, a web adapter for five sites that records whether a test worked, traffic capture for those browser runs with first party and third party labels and the owners of the contacted hosts, the recording of canary events with the control checks and the self-test, a private experiment report, a one-page result of the one-day test, the setup for the seven hand-made Canarytokens links of the one-day test, the sending of each website's own link in a message, a safety stop that ends all sending of bait from a database for good once its control link is opened or another test's bait is found in a run's traffic, and the keeping of what was captured when a run is stopped, crashes or is killed, marked as partial traffic. No link has been made and no bait has been sent yet.

## The idea in four lines

1. Make a fake secret (a canary) that exists in one place only.
2. Send it inside a normal-looking message to one AI tool.
3. Watch where the tool's page sends the message, and wait.
4. If anyone uses the fake secret, the message given to that tool has leaked.

It is like marking a banknote and giving it to one shopkeeper. If the note turns up with a thief, you know where it came from.

## Why

- People type passwords, code, health questions and ID numbers into AI tools.
- Dragos showed in November 2026 that even paid AI providers leak prompts: 3 were breached and did not know.
- The small third-party tools (free AI chat sites, Telegram AI bots, AI browser extensions) are tested by nobody on a regular basis.

## What it produces

- A public leak board that ordinary people can read.
- A block list for company security teams.
- Evidence reports for tool makers and app stores.

## What it never does

- It never attacks a tool, logs in to anyone's system or uses stolen data.
- It never calls a tool "safe". The best result is "No alarm so far".

## Documents

| File | What it covers |
| --- | --- |
| [PRD.md](PRD.md) | What the product must do |
| [RESEARCH.md](RESEARCH.md) | Earlier studies and what is still open |
| [TARGETS.md](TARGETS.md) | The tools to test first |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The parts of the system and how they connect |
| [TECH-STACK.md](TECH-STACK.md) | The tools chosen and why |
| [DATA-MODEL.md](DATA-MODEL.md) | What is stored |
| [EVIDENCE-RULES.md](EVIDENCE-RULES.md) | What counts as a leak and what does not |
| [THREAT-MODEL.md](THREAT-MODEL.md) | How the system itself could fail or be attacked |
| [ETHICS-AND-LEGAL.md](ETHICS-AND-LEGAL.md) | What the system is allowed to do |
| [ROADMAP.md](ROADMAP.md) | The releases, their tasks and checks |
| [CANARYTOKENS-SETUP.md](CANARYTOKENS-SETUP.md) | How to make and store the seven bait links of the one-day test |

## Code

| Path | What it holds |
| --- | --- |
| `src/canarychat/` | One module per part in [ARCHITECTURE.md](ARCHITECTURE.md) section 2, and `canarytokens.py` with its empty example file for the hand-made links of release 1 |
| `src/canarychat/adapters/` | The web, Telegram and extension adapters |
| `src/canarychat/adapters/sites/` | One small file per website |
| `tests/` | pytest tests |
| `.github/workflows/tests.yml` | Runs every test on Ubuntu, on GitHub, for each push and pull request |
| `data/` | The bait database and its backups, the file with the Canarytokens links, the saved alert emails, the saved traffic, the capture proxy's own certificate, the ownership list and the reports. Private, never committed |

Set up and test, with [uv](https://docs.astral.sh/uv/) installed:

```
uv sync                         # Python 3.12, Playwright, mitmproxy, tldextract, pytest
uv run playwright install chromium
uv run pytest
uv run python -m canarychat.db  # creates data/canarychat.sqlite
uv run python -m canarychat.db --check  # says whether the database is sound; only reads it, and makes or repairs nothing
uv run python -m canarychat.db --backup  # writes a checked backup of the database to data/backups/; only reads the database, and writes over nothing
uv run python -m canarychat.owners fetch  # downloads the list that says which company owns which site, to data/owners/
uv run python -m canarychat.runner  # sends one question with no bait to each website; records the result and the traffic
uv run python -m canarychat.owners label  # fills in the owners of stored requests that have none
uv run python -m canarychat.owners record SITE "OWNER" "WHERE IT WAS VERIFIED"  # a person records the owner of a site the list does not know
uv run python -m canarychat.owners withdraw SITE "WHY"  # takes such a record back
uv run python -m canarychat.reports  # writes the private experiment report to data/reports/
uv run python -m canarychat.reports result 2026-12-03 14:30  # writes the one-page result of the one-day test, with the UTC time at which you looked at the control link
uv run python -m canarychat.canarytokens init   # writes the empty private file data/canarytokens.toml (CANARYTOKENS-SETUP.md)
uv run python -m canarychat.canarytokens check  # says what is missing or wrong in that file; uses no internet
uv run python -m canarychat.canarytokens store  # stores its seven links as bait; sends nothing
uv run python -m canarychat.canarytokens self-test FILE  # records the saved alert email of the self-test
uv run python -m canarychat.canarytokens alert FILE  # the same for any saved alert; one for the control link is recorded as a control alarm and stops all sending of bait for good, one for a website link as an access to that bait
uv run python -m canarychat.runner --plan  # says which website would get which stored link; contacts nothing
uv run python -m canarychat.runner --send-bait deepai  # sends that website the message with its own link, once (or: all)
uv run python -m canarychat.runner --recover  # stores the traffic of runs that a killed program left unfinished; contacts nothing
uv sync --extra telegram        # adds Telethon, needed from version 0.2
```

Every push and pull request is tested on GitHub: `.github/workflows/tests.yml` installs the project and the browser as above and runs `uv run pytest` on Ubuntu. The tests use folders of their own, dummy records and local stand-in websites; they read no secret and contact no real website.

Every command works on the `data` folder of this project folder, in whatever folder it is started. Started elsewhere, for example with `uv run --project PROJECT-FOLDER python -m canarychat.reports`, it opens the same database and makes no file where it was started. Only a file that you name in a command (`FILE`) is read from the folder you are in. Where the code runs as a copy outside its project folder, the variable `CANARYCHAT_PROJECT` must hold the full path of the project folder; without it such a copy does nothing.

Owner: Kavin Harish.
