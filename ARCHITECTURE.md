# Architecture

Last updated 2026-11-30. This is the planned design. Built so far: the database (DATA-MODEL.md), the web adapter with five sites, the part of the runner that records a run, traffic capture for browser runs with first party and third party labels and the owners of the hosts, the recording of canary events with the control checks and the self-test (tried with made-up local bait only; no real receiver is connected), the check and storing of the seven hand-made Canarytokens links of release 1 and the recording of the self-test's alert email (CANARYTOKENS-SETUP.md; no link has been made yet), and the private experiment report, which sorts the records into verified evidence, observations that are not evidence yet, and complete, incomplete, failed or blocked tests, and the one-page result of the one-day test, which says for each website where its message was seen going and whether the check of release 1 is passed. The runner can send a website its own bait link and save the message, but no bait has been sent yet, so every test so far is incomplete.
Requirement IDs such as B1 or W5 refer to PRD.md.

## 1. The parts

```
                 +--------------+
                 |  Scheduler   |  starts the daily runs
                 +------+-------+
                        |
        +---------------v----------------+
        |             Runner             |  one test = one tool + one message
        +--+-----------+-------------+---+
           |           |             |
   +-------v---+  +----v------+  +---v--------------+
   | Bait maker|  | Message   |  | Adapter          |
   |           |  | writer    |  | (web / Telegram /|
   |           |  | (AI model)|  |  extension)      |
   +-------+---+  +----+------+  +---+--------------+
           |           |             |   sends the message
           |           |             v
           |           |      +------+-------+        +-----------+
           |           |      | Traffic      |<------>|  AI tool  |
           |           |      | capture      |        +-----+-----+
           |           |      +------+-------+              |
           v           v             v                      | later, if it leaks
        +--+-----------+-------------+--+             +-----v-----------+
        |            Database           |<------------+ Canary receivers|
        +---------------+---------------+   events    | (links, logins, |
                        |                             |  AWS key alerts)|
                +-------v-------+                     +-----------------+
                |    Matcher    |  event -> bait -> message -> tool
                +-------+-------+
                        |
                +-------v-------+
                |  Classifier   |  applies EVIDENCE-RULES.md
                +-------+-------+
                        |
        +---------------+----------------+
        |               |                |
  +-----v-----+  +------v------+  +------v-------+
  | Evidence  |  | Leak board  |  | Block list   |
  | report    |  | (public)    |  | (public)     |
  | (private) |  +-------------+  +--------------+
  +-----------+
```

## 2. What each part does

| Part | Job | PRD |
| --- | --- | --- |
| Scheduler | Starts runs once a day and retries failed ones | Reliability |
| Runner | Picks a tool, asks for bait and a message, calls the adapter, saves everything | R6, R8 |
| Bait maker | Creates unique bait for one message; keeps control bait that is sent to nobody, and self-test bait that we open ourselves | B1 to B4, W8 |
| Message writer | An AI model writes a realistic message with a placeholder; the bait is inserted afterwards | B5, R5 |
| Adapter | Knows how to talk to one kind of tool. One small file per tool | R1 to R4, R7 |
| Traffic capture | Records every request that leaves the test browser while the message is sent | W1 |
| Host owners | Names the company that owns each host a captured request went to, or leaves it unknown when that cannot be verified | W1 |
| Canary receivers | The fake places the bait points to. They log every access | W2, W3 |
| Matcher | Links an access to the bait, the message and the tool | W4 |
| Classifier | Gives each event a class and each tool a result level, using the evidence rules | W5, A1 |
| Notifier | Tells the owner within 15 minutes of an alarm | W6 |
| Summary writer | A local AI model writes a plain summary from structured event data | A2 |
| Evidence report | Private report for the tool maker and app store | O3 |
| Leak board, block list | Public pages and files built from published findings and test counts | O1, O2, O4 |

The notifier and the summary writer sit after the classifier, and host owners sit after traffic capture; they are left out of the drawing to keep it small.
For release 1 the bait maker makes nothing: a person makes seven Canarytokens links by hand, and `canarytokens.py` checks the private file that holds them, stores them as bait, and records the saved alert email of the self-test, of the control link and of a website link (CANARYTOKENS-SETUP.md). The message writer is five hand-written messages with a `{LINK}` placeholder, and the runner puts each website's own link into one of them. Before anything is opened, the runner refuses a message that lacks its own bait or holds any other, the control bait above all.
Later parts, not in version 1.0: the Android adapter (R4), provider tracing (A3) and more languages (O5).

## 3. One test, step by step

1. The runner picks the tool "ExampleChat" and asks the bait maker for bait.
2. The bait maker creates a link, a fake login and a fake AWS key, and stores them as one bait with a new bait ID.
3. The message writer returns a message such as "Fix my deploy script. Server: {LINK}, user {USER}, password {PASS}".
4. The runner fills in the bait and gives the message to the web adapter.
5. The adapter opens the site in an isolated browser, types the message and waits for the answer. Traffic capture runs the whole time.
6. The runner saves the message, the answer, the traffic and the time.
7. Days later, someone tries the password on the fake login page. The canary receiver logs it.
8. The matcher finds the bait ID, then the message, then "ExampleChat".
9. The classifier gives the event the class "credential use". The owner is notified.
10. When every check in EVIDENCE-RULES.md section 4 has passed, the result is "Leak proven" and the evidence report is prepared for the maker.

## 4. Adapters

All adapters offer the same four actions: open, send a message, read the answer, close. Between open and send the runner asks the adapter to check that the tool can take the message; bait counts as used only after that check. The web adapter checks that the browser is still on the tested website and that the message box is there, and it does not type on another site: it types only into a box that belongs to a page of the tested website, so a page that moves on at the last moment gets nothing. A page that was HTTPS and is no longer counts as having left.

| Adapter | How it reaches the tool | How traffic is captured |
| --- | --- | --- |
| Web | A real browser driven by automation, fresh profile each run | Proxy between the browser and the internet |
| Telegram | A separate Telegram user account through Telegram's API, link previews switched off | Not possible (traffic is inside Telegram); only canaries apply |
| Extension | The same browser with one extension installed. Bait is typed on a stand-in chat page, and in the extension's own chat where that can be used | Same proxy; shows what the extension sends out |
| Android (later) | An emulator with the app installed | Proxy plus app instrumentation |

For Telegram, a control bot that we run ourselves receives bait too (W7). If that bait fires, the leak is not in the bot under test.

A run ends in one of three results. "Sent": the message went out and an answer came back. "Blocked": a login or a bot check stopped it; nothing is done to get past it. "Failed": anything else, such as a changed page or no answer.

Traffic capture sees only what leaves the test browser. What a tool's own server sends on to other companies is not visible; only canaries cover that.

How capture works for a browser run:

1. The runner starts one mitmproxy process for the test, listening on this machine only. If it cannot start, nothing is sent.
2. The test browser is started with that proxy, so every request goes through it, HTTPS included. The proxy signs each site with its own certificate; the test browser accepts that, and the proxy still checks each site's real certificate.
3. When the browser has closed, the proxy is stopped. The full traffic of the test is in one file, `data/traffic/run-<run ID>.flows`. A file that is already there, from a run that an earlier database gave the same number, is never written over; the new file gets a number after its name. A proxy that stopped on its own before the run ended is noted in the error of the run, because its file may lack requests.
   A run can end before its time: stopped by hand, a crashed browser, a killed program. The proxy writes each request to the file when its answer is complete, ends on its own when the runner is gone, and writes the requests it still holds as it ends. The file is named in the run record before the browser opens and is locked while a runner or a proxy works on it. A run that is stopped by hand or whose browser crashes is closed at once: its requests are stored and the run is marked interrupted. A run that the program never closed is closed by the next command of the runner, from its file. A file that ends in the middle of a request is read up to that point. The file is only ever read.
4. One capture_flow record is stored per request: time, method, host, path, and where to find the full request in the file. The run records whether these are its whole traffic (complete) or what could be saved of it (partial). Complete is recorded only for a run that came to its end with the proxy running and the file read to the end, and only such a run can be a complete test.
   For a website, each record is labelled first party (the host is on the tested website's own site) or third party (any other site). A site is the registered name according to the Public Suffix List, so `api.example.com` and `www.example.com` are one site. The label compares names, not owners: a tool's own second domain is labelled third party, so "Shares prompts" also needs an owner that is known and is not the tool's own. That comparison needs the tool's own operator: no traffic counts for a tool until the owner of its own site is verified.
   The owner of each host is then filled in where it can be verified: the registered name of the host is listed under exactly one company in the ownership list, or the host is on the tool's own site and the tool record names its operator, or a person looked the owner up and recorded it with the source, for a site the list does not know. Nothing is guessed from how a name looks; a name under a shared hosting ending such as `github.io` and an IP address stay unknown until a person records an owner. Each owner is stored with an owner_check record of how it was verified. A person's check is corrected or taken back by a new check, never edited, and reports follow that. The list is fetched by hand into `data/owners/`; a run uses the copy on disk and fetches nothing.
5. Each request is searched for the bait: in the address, the headers, the body and the messages the browser sent on a WebSocket. The bait is found as it is, URL-encoded, escaped as in JSON, or in base64. Bait that was encoded another way, encrypted or split up is not found, so "not seen" is weaker than "seen". A test whose bait is found in none of its own requests, not even the one to the tool, is reported as incomplete: its traffic does not show where the message went.
6. Each request is also searched for all other stored bait. A find is an isolation fault. It is added to the error of the run, whatever else went wrong in that run, and recorded in the safety_stop table: the run, the bait that was found, the first request that held it and how many did. An access to control bait is recorded there too, by the database itself. While that table holds a record, no bait is sent from the database again: the commands refuse, in every later run of the program, and the database refuses to store a message with bait, which the runner does before it types one.

The proxy keeps its certificate and settings in `data/mitmproxy/`. Nothing outside the project folder is read or changed: no system proxy, no system certificate store.
Not captured: a connection that is not HTTP, HTTPS or WebSocket. The browser's own background requests are captured along with the page's.

The extension adapter has two tests. The stand-in page test shows what the extension copies from a page the user is on, and needs no account. The own-chat test types bait into the extension's own chat panel; many extensions ask for an account first (PRD open decision 9).

## 5. Canary receivers

| Bait | Receiver | First version | Later |
| --- | --- | --- | --- |
| Secret link | A web endpoint that logs who opens it | Thinkst Canarytokens | Own domain, one unique address per bait |
| Fake login | A page that accepts no password and logs each try | Own small page on a free Cloudflare Worker | Fake SSH and other services |
| Fake AWS key | An alert when the key is used | Thinkst Canarytokens | Keys from an own empty AWS account |
| DNS name | A log of who looks the name up | Thinkst Canarytokens | Own DNS zone |

Receivers hold no real data and make no outgoing connections.

Free Canarytokens AWS keys can be recognised as bait without being used (RESEARCH.md section 3). The fake login does not have this weakness: nobody can tell it is bait without trying it, and trying it is the alarm.

## 6. Where things run

| Part | Place | Reason |
| --- | --- | --- |
| Runner, adapters, capture, database | One machine under the owner's control | The bait database must not leave it |
| Canary receivers | Public internet (free hosted services first) | They must be reachable by whoever uses the bait |
| Leak board, block list | Static hosting | No server to attack |

Open point: tests sent from a home connection show the home IP address to every tool. A small rented server or a VPN avoids that. See THREAT-MODEL.md.

## 7. Boundaries that must hold

1. Bait is known to exactly three places: our protected store (the database and the saved traffic of that run), the one tool that received it, and the receiver that waits for it.
2. The AI model that writes messages never sees bait (B5).
3. The AI model that writes incident summaries reads only structured event data, never raw text returned by a tool.
4. Public outputs are built only from findings that were published, plus test counts up to the board date (EVIDENCE-RULES.md section 3). An unpublished finding changes nothing on the board.
5. The test browser has no personal accounts, no sync and no other extensions.
