# Tech stack

Last updated 2026-11-29. In use so far: Python 3.12, uv, Playwright with Chromium, mitmproxy, tldextract, SQLite, pytest and GitHub Actions. Telethon is declared in `pyproject.toml` but not used yet. The rest are proposals.
Rule for choosing: free, well known, and already used by the earlier studies where possible.

| Need | Choice | Why | Other option |
| --- | --- | --- | --- |
| Language | Python 3.12 | Every tool below has a Python interface; the UC Davis code is Python | TypeScript |
| Packages and environment | uv, with a standard `pyproject.toml` and a lock file | One command installs Python 3.12 and the same library versions every time | pip and venv |
| Browser automation | Playwright with Chromium | Fresh profile per run, can load one extension, records traffic | Selenium |
| Traffic capture | mitmproxy | Used by the UC Davis study; their parser can be reused; saves full requests | Browser HAR files only |
| Telegram | Telethon (user account API) | A bot account cannot message other bots; a user account can | Pyrogram |
| Database | SQLite, one file | No server; easy to back up and to encrypt as a file | PostgreSQL |
| Links, AWS keys and DNS names, first version | Thinkst Canarytokens (free) | Dragos started the same way; no server needed | Self-hosted Canarytokens |
| Fake login page, from version 0.1 | A free Cloudflare Worker on its free address | Accepts nothing, logs every try; no domain or server needed | Honeypot software such as Cowrie (for SSH, later) |
| Bait, later | Own domain on the same Cloudflare Worker | One unique address per bait, created by code | Small rented server |
| AI model for messages and summaries | A local model through Ollama | Free; bait and evidence never leave the machine | Paid API (not for anything that contains bait) |
| First party or third party | The Public Suffix List, through tldextract with the copy of the list that comes inside the package | Says where the registered name of a host ends (`co.uk`, `github.io`); used offline, nothing is fetched or cached | Comparing the last two labels of the name, which is wrong for such endings |
| Domain ownership data | The entity list of DuckDuckGo Tracker Radar, kept in `data/owners/` and not in this repository | Used by the UC Davis study to tell first party from third party; about 19,000 companies and 38,000 sites | The Disconnect list (not used yet); manual labelling |
| Scheduling | The operating system's scheduler (launchd or cron) | Nothing extra to run | A workflow tool |
| Leak board | Static HTML built by a script, on static hosting | No server to attack | A web application |
| Tests | pytest, run on the Mac by hand and on Ubuntu by GitHub Actions for each push | Standard; free for a public repository, and a second system besides the Mac | |
| Android, later | Android emulator, mitmproxy, Frida, Androguard | The set named in the IMDEA paper | Instrumented phone |

## Notes

- The Tracker Radar data is licensed CC BY-NC-SA 4.0: the source must be named, the use must be non-commercial, and changed copies must keep the same licence. That is why the list is fetched to the private data folder and not committed. Owner names shown in public must name the source.
- The AI model that writes messages must be local or must never be given bait. A paid API would itself be an AI provider that sees the prompt.
- Canarytokens AWS key alerts arrive 2 to 30 minutes after use. The matcher must allow for that.
- Free Canarytokens AWS keys can be recognised as bait without being used (RESEARCH.md section 3). Self-hosted Canarytokens or keys from an own AWS account avoid that; both need an AWS account and a check of AWS rules.
- Creating Canarytokens in bulk on the free site is not confirmed. The first version can create them by hand in small batches.
- The project folder must not sit inside a cloud-synced folder, because the bait database would then be copied to a third party.

## Cost

| Item | Cost |
| --- | --- |
| All software above | Free |
| Canarytokens | Free |
| Cloudflare Worker (from version 0.1) | Free tier |
| Domain name (later, optional) | About ₹800 a year |
| Rented server or VPN (optional, see THREAT-MODEL.md) | About ₹400 to ₹1,200 a month |

## Not decided

The first three are also in PRD.md section 14.

1. Database encryption: an encrypted disk volume, or encryption inside the database file (PRD decision 8).
2. Whether tests are sent from the owner's laptop or from a rented server or VPN (PRD decision 7).
3. Canarytokens plus a Cloudflare Worker address, or an own domain and server from the start (PRD decision 3).
4. Which local model to use; it only has to write short, varied messages.
