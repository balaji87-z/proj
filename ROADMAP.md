# Roadmap

Last updated 2026-11-29. Releases match PRD.md section 12. No dates are promised.
Each release ends with a check. The next release starts only when the check passes.

## Release 0: research and decisions

Status: partly done.

| Task | State |
| --- | --- |
| Read the Dragos study | Done |
| Read the UC Davis study and its code | Done (README and method) |
| Read the IMDEA study | Done (method and results; GitHub artifacts not opened) |
| Candidate websites | 77 listed and checked in a browser; 27 work without login (20 are needed) |
| Candidate Telegram bots | 17 listed with user counts; 3 more needed |
| Candidate extensions | 9 named; store IDs and 10 more needed |
| Check each website in a browser: does chat work without login? | Done 2026-11-29 (automated browser; results in TARGETS.md section 2) |
| Legal questions listed | Done; lawyer check not done |
| Check each candidate extension: does its own chat work without an account? | Not done |
| Decisions in PRD section 14 (nine) | Waiting for the owner |

Check before release 1: 5 websites confirmed to work without login. Passed on 2026-11-29: 27 confirmed.
Check before release 2: 20 websites confirmed, 20 bots listed, and the nine PRD decisions made. The website part passed on 2026-11-29: 27 confirmed.

## Release 1: one-day test

Goal: prove the method works end to end at the smallest size.

1. Create 5 bait links by hand on Canarytokens, plus 1 control link (sent to nobody) and 1 self-test link. The steps are in CANARYTOKENS-SETUP.md.
2. Open the self-test link ourselves and confirm the alarm arrives.
3. Send one message to each of 5 websites in a clean browser with traffic capture on.
4. Save the traffic and list every company each site contacted.
5. Write a one-page result.

Check: for each of the 5 sites, a list of the companies its page sent the message to; the self-test alarm arrived; the control link stayed silent.
Needs from the owner: an email address where alarms are sent.

State on 2026-11-29: not done. No Canarytokens link has been made (steps 1 and 2), and no bait has been sent (step 3).

| Step | State |
| --- | --- |
| 1. Seven links | Prepared, not done. Built: an empty private file for the seven links (`data/canarytokens.toml`, never committed, readable by the owner only), a check of that file, and a command that stores the links as bait, the control link first. None of them uses the internet, and none prints a link. The check refuses a file that others can read, a link that is not a Canarytokens link, the same link or memo twice, and anything but 5 website links, 1 control link and 1 self-test link. Waiting for the owner: the email address, and making the links by hand (CANARYTOKENS-SETUP.md) |
| 2. Self-test | Prepared, not done. Built: a command that reads the saved alert email, finds the stored link by the token in the alert, and records it as the self-test alarm, after which the report shows that day's self-test as passed. It refuses an alert whose token is in no stored link, an alert for the control link or a website link (it says which), a reminder that is not the memo of the self-test entry, a time before the link was stored, and a file that others can read. The same alert given twice is recorded once. An alert from more than 45 minutes after storing is recorded but does not count. It uses no internet and prints no token, link or address. Waiting for the owner: opening the stored self-test link and saving the email (CANARYTOKENS-SETUP.md step 5). Open: an alert for the control link or a website link is refused, not recorded; the command cannot prove that an email came from Canarytokens |
| 3. One message to each website | Built, not run: no bait has been sent and no website was contacted with bait. The web adapter sent a question with no bait to each of the 5 sites with traffic capture on, and read the answer. Built since: the runner takes each website's own link from the setup file, puts it into one of five hand-written messages, sends it with traffic capture on, and saves the message and the answer with the run. A plan command says what would be sent and contacts nothing. Nothing is sent until all seven links are stored, the self-test alarm is recorded and no control alarm exists. A message is refused before any browser opens unless it holds its own link and no other; the control link and the self-test link can be in no message, and the database refuses them too. A link goes into one message only. A link counts as used from the moment it could have been typed; a website that fails before that keeps its link. The web adapter does not type once the browser has left the tested website. Each run's traffic is also searched for every other link, and a find stops the sending and marks the test incomplete. Tried only with stand-in websites on this machine. Waiting for the owner: steps 1 and 2, then the decision to send |
| 4. Companies each site contacted | Built, tried on traffic without bait (see below) |
| 5. One-page result | Not done |

For step 4, each captured request now says whether it went to the tested site or to another site, and names the company that owns the other site where the ownership list knows it. The private report lists these companies for each tool. A site the list does not know is shown as "owner unknown" until a person looks the owner up and records it with the source that verified it.

## Release 2: version 0.1 (websites)

1. Database and records from DATA-MODEL.md.
2. Bait maker with links, fake logins and AWS keys; daily control bait and daily self-test.
3. Web adapter and adapters for 20 websites.
4. Traffic capture, with first party and third party labels.
5. Canary receivers (Canarytokens, and a fake login page on a free Cloudflare Worker) and the matcher.
6. Classifier following EVIDENCE-RULES.md.
7. Daily scheduled runs, with retry and a breakage report.
8. Alarm notification to the owner.
9. Private report of results.

Check: 7 days of runs with no manual work; every event matched to one tool and message; control bait silent; the self-test alarm arrives every day.
Needs from the owner: a decision on where tests are sent from (laptop or rented server), and a free Cloudflare account.

State on 2026-11-29. Some of this was built before release 1 passed its check, because it could be tried with made-up local data.

| Task | State |
| --- | --- |
| 1. Database | Built. Version 2 added the owner checks; an older database is brought up to date when it is opened. An update that fails leaves the file as it was and usable |
| 2. Bait maker | Partly: bait can be stored, the seven hand-made links of release 1 can be checked and stored from a private file, and each website's own link is put into a hand-written message; nothing makes the values yet, and no AI model writes the messages |
| 3. Web adapter | Partly: the adapter and 5 of 20 sites. It can send a message with bait, which the runner saves; it checks the page before the bait is given to it, and does not type once the browser has left the tested website. No bait has been sent to a real site |
| 4. Traffic capture | Built for website runs: every request is saved, searched for the bait, labelled first party or third party against the website being tested, and given an owner where one can be verified. The owner comes from an exact match of the host's registered name in the DuckDuckGo Tracker Radar entity list, or from the tool record for the tool's own site; in every other case it stays unknown. The report counts traffic as verified only when the owner is known and is not the tool's own, and only for a tool whose own operator is verified: a check that stands names the owner of the tool's own site. For a site the list does not know, a person can record the owner together with where it was verified, correct that record with a new one, or take it back. Every stored owner points to the record of how it was verified (the copy of the list, the tool record, or the person's source); the database refuses an owner without one, and a name without one, or one that was taken back, is shown as unknown and never counts. Open: a way for a person to overrule an entry of the list that is wrong; who made a manual check is not stored, because the project has one owner; a person still confirms the owner before any claim |
| 5. Receivers and matcher | Partly: an alert in hand is recorded and traced to its tool, and the saved alert email of the Canarytokens self-test is read, checked and recorded; no real receiver is connected |
| 6. Classifier | Partly: control alarm, self-test and the control checks; the other six classes and the result levels are missing |
| 7. Daily runs | Partly: the daily limit and the recording of failed and blocked runs; no schedule, retry or breakage report |
| 8. Alarm notification | Not started |
| 9. Private report | Built in a basic form. It also lists, for each tool, the owners of the sites its test runs contacted, with "owner unknown" where none is verified, and the owners that a person recorded with their sources |

A test pass on 2026-11-29 over the owner checks, the report and the update of a version 1 database found three faults, now fixed and covered by tests:

- An update of the database that failed half way changed nothing, but kept the file locked until the program ended.
- A check of an owner that replaces itself, which only hand-written SQL can make, made the report run for ever. It now reads as owner unknown.
- A line break in an owner's name or in a source broke the tables of the report. Names and sources are now stored on one line, and the report keeps every cell on one line.

Also changed: the tool's own owner is recognised whatever the capital letters, spaces and punctuation in the name, so "Example Chat, Inc." and "example chat inc" are one owner. The commands of the runner, the report, the database and the owners now have tests too.

Decided on 2026-11-29, the stricter rule: traffic counts as evidence that a message went to another company only for a tool whose own operator is known and verified. Before, when nobody had recorded who runs a tool and the list did not know the tool's site, a host with a verified owner counted as another company even if it was the tool's own. Now the report counts no traffic for a tool until a check that stands names the owner of the tool's own site: the ownership list names the site, the tool record names the operator and the stored requests were labelled from it, or a person recorded the owner with its source. A name in the tool record with no such check does not count yet, and a check that was taken back stops counting. The report gives this as the reason next to each observation, and names the tools whose operator is not verified in the section on where requests went. No test of a browser extension can meet the rule yet, because its requests have no first party label.

## Release 3: version 0.2 (Telegram bots and extensions)

1. Telegram adapter, with link previews off.
2. Our own control bot.
3. Adapters for 20 bots.
4. Extension adapter: isolated browser, one extension; bait typed on a stand-in chat page, and in the extension's own chat where that can be used.
5. 10 extensions.

Check: 20 bots and 10 extensions tested daily for 7 days.
Needs from the owner: a separate Telegram account for the project, on a second phone number that belongs to the owner.

## Release 4: version 0.3 (AI parts)

1. Local AI model writes varied messages with placeholders.
2. Local AI model writes incident summaries from structured data.
3. Check that summaries match the raw evidence.

Check: 50 summaries compared by hand with the evidence, none wrong.

## Release 5: version 1.0 (public)

1. Evidence report template and disclosure process.
2. Leak board and block list, built from published findings and from test counts up to the board date (EVIDENCE-RULES.md section 3).
3. Open data export.
4. Lawyer check done (ETHICS-AND-LEGAL.md section 5).
5. The other documents: disclosure policy, test plan, runbook, security, contributing, licence, changelog.

Check: PRD section 11 is met: 50 tools (20 websites, 20 bots, 10 extensions) tested daily for 30 days, at least 5 findings sent to makers, board and block list public.

## Later

- Android AI apps on an emulator.
- Finding the provider behind a wrapper tool.
- Own domain, own AWS keys, more kinds of fake service.
- Leak board in Tamil and Hindi.

## What can delay the plan

| Risk | Effect |
| --- | --- |
| Websites that work today stop working (only 27 of 77 candidates worked on 2026-11-29, and 14 were gone, had moved or had changed product) | Fewer than 20 sites are tested until new candidates are found |
| No bait is used in the first weeks | "Leak proven" results come late; traffic results still arrive |
| The lawyer check takes long | Version 1.0 waits; testing continues in private |
| Sites change often | Time goes to fixing adapters |
| Many extensions need an account or payment for their own chat | Those extensions get the stand-in page test only |
