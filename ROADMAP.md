# Roadmap

Last updated 2026-11-30. Releases match PRD.md section 12. No dates are promised.
Each release ends with a check. The next release starts only when the check passes.

## Order of work from here

Written on 2026-11-29 from the state of the releases below: it puts the open tasks in the order in which they can be done, and says who does each. On 2026-11-30 the order was checked against the code and the other documents, and what it lacked was added: the encryption of the bait database, the reading of the terms of use, the look at the control link, the tasks of the owner for releases 2 and 3, and the run without bait on the day of the test. Each has its entry in the releases below. A stage starts only when the check of the one before it has passed.

Where the project stands: release 1 is built but for the two open tasks of stage 2, and not run (no Canarytokens link exists, and no bait has been sent). Release 2 is partly built: the database, the traffic capture, the owners, the report and the backup are there; the receivers, the matcher, the result levels, the notification and the daily runs are not. The nine decisions of PRD.md section 14 wait for the owner.

Stage 1: decisions that only the owner can make.

| Decision | Needed before |
| --- | --- |
| An email address of the project for the alarms of Canarytokens | Release 1 |
| Where tests are sent from: the owner's laptop, or a rented server or VPN (PRD decision 7) | Release 1 |
| Whether sites whose terms forbid automated use are skipped (PRD decision 5) | Release 1 |
| How the bait database is encrypted (PRD decision 8) | Release 2 |
| Fake servers: Canarytokens and a Cloudflare Worker, or an own domain (PRD decision 3) | Release 2 |
| Whether a tool that needs an account may be tested with one project account (PRD decision 9) | Release 3 |
| Which AI model writes the messages (PRD decision 4) | Release 4 |
| Waiting period before a tool is named: 30, 90 or 120 days (PRD decision 2) | Release 5 |
| The final name, and whether the code is open source (PRD decisions 1 and 6) | Release 5 |

The decision on terms needs to know what the terms say. So the terms of use of the five websites of release 1 are read first, and what each says about automated use is recorded in TARGETS.md section 8, with the address of the terms and the day they were read. A person reads them; it is no test, and nothing is typed into a site. If the decision is to skip such sites, a site whose terms forbid automated use is taken out of the one-day test, and the next site that works without login takes its place. That site needs an adapter of its own before stage 3.

The rest of PRD decision 5, the legal check for publishing, is the lawyer check of stage 7. The checks in release 0 below ask for each decision before the release named here.

Stage 2: what release 1 still lacks in the code. All of it can be built and tried with made-up data on this machine.

1. Done on 2026-11-30 (see the alert for a website link below): record an alert for a website link. The alert command refused it, so an access to bait during the test could not be put on record.
2. Done on 2026-11-30 (see the one-page result below): the one-page result (release 1, step 5), written by a command from the stored runs. It names the moment up to which the control link was silent (the check of release 1 below).
3. Requests that go around the proxy (WebRTC): block them in the test browser, or mark such a test in the report.
4. A backup made by the program before bait is sent and before an older database is brought up to date.
5. Every test passes on the Mac and on GitHub.

Stage 3: run release 1. The owner does each step by hand; no step is done by a program on its own.

1. On the day of the test, before a link is made: `owners fetch`, then `runner` with no bait. It sends each of the five websites one question that holds no bait, with traffic capture on. Go on only if every website says `sent` and the question was seen going to a host. A website that does not answer, or whose question is seen in no request, gets its adapter repaired first, or another website takes its place. Websites change often, and they were last tried on 2026-11-29. Found here, a fault costs no link and no self-test; found while bait is sent, it costs the day. This run uses no link, and it is one of the at most 10 runs a day for a website.
2. Make the seven links by hand on Canarytokens (CANARYTOKENS-SETUP.md). A link is never pasted anywhere but into the private file.
3. `canarytokens init`, fill in the file, `canarytokens check`, `canarytokens store`.
4. Open the self-test link within 45 minutes, save the alert email, `canarytokens alert FILE`.
5. `runner --plan`: nothing may block the sending.
6. `db --backup`, then `runner --send-bait`, one website at a time, all on the same day.
7. `reports`. For each site shown as "owner unknown", look the owner up and record it with its source: `owners record`.
8. Look at the control link without opening it (CANARYTOKENS-SETUP.md step 8), then write the one-page result with the day and time of that look: `reports result DATE TIME`. It says which parts of the check of release 1 hold.

Check: the check of release 1 below.

Stage 4: release 2, in this order. The owner first: a free Cloudflare account for the fake login page, if PRD decision 3 keeps the Worker. Item 3 cannot be finished without it.

1. Encrypt the bait database in the way the owner decided (PRD decision 8): an encrypted disk volume, or encryption inside the database file. It comes first, because it changes how every command opens the database (the one place in `db.py`), and with it the check of the database, the backup and the update of an older database. A backup is encrypted like the database (EVIDENCE-RULES.md section 4, check 4). The decision also says what holds for the other private files that hold bait: the saved traffic, the file with the links and the saved alert emails.
2. Decide how a record changes after it is written (fields that are filled once, or a new record for each later fact), then build the daily hash of the records (DATA-MODEL.md rule 9).
3. Receivers: alerts of Canarytokens are fetched, not saved by hand; the fake login page on the Worker.
4. The matcher: every event tied to one bait, one message and one tool.
5. The classifier: the six classes that are missing, and the result levels of EVIDENCE-RULES.md.
6. The notification to the owner within 15 minutes of an alarm.
7. The bait maker: the program makes the values, the daily control bait and the daily self-test.
8. Adapters for 15 more websites, from the 27 confirmed in TARGETS.md. The terms of use of each are read and recorded first (TARGETS.md section 8), and the decision on terms is applied before its adapter is built.
9. Daily runs on a schedule, with retry and a breakage report; restore of a backup.

Check: the check of release 2 below.

Stage 5: release 3, in this order.

1. The owner: a separate Telegram account for the project, on a second phone number that belongs to the owner, and PRD decision 9.
2. Read Telegram's API terms in full (https://core.telegram.org/api/terms), and record in ETHICS-AND-LEGAL.md section 4 what they say about messaging bots from a user account. No bot is messaged before that.
3. Fill TARGETS.md: 3 more bots, and for each of the 20 who runs it and whether it answers without payment; the store IDs and user counts of the nine extensions, and 10 more extensions; and for each extension whether its own chat works without an account (release 0, not done).
4. The Telegram adapter with link previews off, our own control bot and 20 bots.
5. The extension adapter and 10 extensions.

Check: the check of release 3 below.

Stage 6: release 4. A local AI model writes the messages, then the incident summaries from structured data only. Check: the check of release 4 below.

Stage 7: release 5. The lawyer check comes first, before any finding is made public (ETHICS-AND-LEGAL.md section 5). Then the evidence report and the disclosure process, the leak board, the block list and the data export, and the other documents. Check: the check of release 5 below.

What holds at every stage:

- No bait goes to a real website until the program allows it: seven links stored, a self-test alarm of the same day, no control alarm.
- The bait database, the file with the links, saved traffic and saved alert emails are never committed.
- Each step ends with tests and an entry in this file.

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
| Read the terms of use of the five websites of release 1: what does each say about automated use? | Not done (TARGETS.md section 8) |
| Check each candidate extension: does its own chat work without an account? | Not done |
| Check each candidate bot: who runs it, and does it answer without payment? | Not done |
| Read Telegram's API terms in full | Not done (ETHICS-AND-LEGAL.md section 4) |
| Decisions in PRD section 14 (nine) | Waiting for the owner |

Check before release 1: 5 websites confirmed to work without login. Passed on 2026-11-29: 27 confirmed.
Check before bait is sent in release 1 (stage 3): the terms of use of the five websites are read and recorded, and the decision on terms is made and applied. Not passed.
Check before release 2: 20 websites confirmed, and the decisions made that the table of stage 1 above names for release 1 and release 2. The website part passed on 2026-11-29: 27 confirmed. The decisions wait for the owner.
Check before release 3: 20 bots listed and checked for whether they answer without payment; the extensions listed with their store IDs (the nine that are named and 10 more) and checked for whether their own chat works without an account; Telegram's API terms read in full; and PRD decision 9 made. Not passed: 17 bots are listed and none is checked, the nine extensions have no store IDs and are not checked, the 10 more are not listed, the terms are not read in full, and the decision waits for the owner.
Check before release 4: PRD decision 4 made. Check before release 5: PRD decisions 1, 2 and 6 made, and the lawyer check done. None is passed.

Changed on 2026-11-30: the check before release 2 asked for 20 bots listed and all nine decisions made. Release 2 tests websites only, and the order of work above leaves the bots and five of the decisions to the releases that use them. So each is now asked for before the release that needs it, and nothing was dropped. PRD.md section 12 says the same.

## Release 1: one-day test

Goal: prove the method works end to end at the smallest size.

1. Create 5 bait links by hand on Canarytokens, plus 1 control link (sent to nobody) and 1 self-test link. The steps are in CANARYTOKENS-SETUP.md.
2. Open the self-test link ourselves and confirm the alarm arrives.
3. Send one message to each of 5 websites in a clean browser with traffic capture on.
4. Save the traffic and list every company each site contacted.
5. Write a one-page result.

Check: for each of the 5 sites, a list of the companies its page sent the message to; the self-test alarm arrived; the control link stayed silent.
When the control link is judged: at the moment the one-page result is written, and not before every website has had its message. It counts as silent when all of these hold at that moment: no alert with the memo of the control link is in the mailbox of the project, the spam folder included; the history on the management page of the link shows no access, where that address was kept; and the database holds no control alarm and no other cause of the safety stop from before that moment. The report alone is not enough, because it knows only the alerts that were recorded by hand. The one-page result gives the day and time of this look in UTC, and says that the control link was silent up to then. It says nothing about the time after.
A control alarm that comes later is recorded like any other and stops the sending. The one-page result takes nothing back: written again with the same time of the look, it gets a line that names the alarm. What it says about where the messages went rests on our own traffic and stands; no access to bait counts as evidence after that (EVIDENCE-RULES.md section 4, check 2).
Needs from the owner: an email address where alarms are sent, a decision on where tests are sent from, and a decision on sites whose terms forbid automated use (stage 1 above). The terms of the five sites are read before that decision.

State on 2026-11-29: not done. No Canarytokens link has been made (steps 1 and 2), and no bait has been sent (step 3).

| Step | State |
| --- | --- |
| 1. Seven links | Prepared, not done. Built: an empty private file for the seven links (`data/canarytokens.toml`, never committed, readable by the owner only), a check of that file, and a command that stores the links as bait, the control link first. None of them uses the internet, and none prints a link. The check refuses a file that others can read, a link that is not a Canarytokens link, the same link or memo twice, and anything but 5 website links, 1 control link and 1 self-test link. A link pasted where a memo or a name belongs is refused and never printed. Storing refuses a link whose token is already stored inside another link. Waiting for the owner: the email address, and making the links by hand (CANARYTOKENS-SETUP.md) |
| 2. Self-test | Prepared, not done. Built: a command that reads the saved alert email, finds the stored link by the token in the alert, and records it as the self-test alarm, after which the report shows that day's self-test as passed. It refuses an alert whose token is in no stored link, an alert for a website link, a reminder that is not the memo of the self-test entry, a time before the link was stored, and a file that others can read. The same alert given twice is recorded once. An alert from more than 45 minutes after storing is recorded but does not count. A self-test that counts allows sending on its own day only (see below). It uses no internet and prints no token, link or address. Waiting for the owner: opening the stored self-test link and saving the email (CANARYTOKENS-SETUP.md step 5). An alert for the control link is not refused any more: the same command records it as a control alarm, and with it the safety stop (see below). An alert for a website link is recorded by the same command as an access to that bait, with no class (see the alert for a website link below). Open: the command cannot prove that an email came from Canarytokens |
| 3. One message to each website | Built, not run: no bait has been sent and no website was contacted with bait. The web adapter sent a question with no bait to each of the 5 sites with traffic capture on, and read the answer. Built since: the runner takes each website's own link from the setup file, puts it into one of five hand-written messages, sends it with traffic capture on, and saves the message and the answer with the run. A plan command says what would be sent and contacts nothing. Nothing is sent until all seven links are stored, the self-test alarm is recorded and is from the same day, and no control alarm exists. A message is refused before any browser opens unless it holds its own link and no other; the control link and the self-test link can be in no message, and the database refuses them too. A link goes into one message only. A link counts as used from the moment it could have been typed; a website that fails before that keeps its link. The web adapter does not type once the browser has left the tested website. It types only into the box of a page that is on the tested website, so a page that moves on at the last moment gets nothing, and a page that was HTTPS and is no longer counts as having left. A link that was opened before it was sent is not given out. Each run's traffic is also searched for every other link. A find is marked on the run, also when the run failed for another reason, and marks the test incomplete. It is recorded as a cause of the safety stop, which ends all sending of bait from that database for good (see below). Tried only with stand-in websites on this machine: one test takes the whole way, from the empty file to the report, with five stand-in websites in a real browser through the real capture proxy. Waiting for the owner: steps 1 and 2, then the decision to send |
| 4. Companies each site contacted | Built, tried on traffic without bait (see below). A test counts as complete only when its own link was found in its own traffic; otherwise the traffic does not show where the message went, and the report says so. Saved traffic is never written over, and a capture proxy that stopped before the run ended is noted on the run. A run that is interrupted keeps the requests that were captured until then, stored as partial traffic, and partial traffic never makes a test complete (see interrupted runs below) |
| 5. One-page result | Built, not written: a command writes it from the stored runs (see the one-page result below). No bait has been sent, so there is no test yet that it could report |

For step 4, each captured request now says whether it went to the tested site or to another site, and names the company that owns the other site where the ownership list knows it. The private report lists these companies for each tool. A site the list does not know is shown as "owner unknown" until a person looks the owner up and records it with the source that verified it.

A review of the whole release 1 workflow on 2026-11-29 (the links, the self-test, the sending, the traffic capture and the report, taken together) found these faults. All are fixed and covered by tests. Only stand-in websites on this machine were used; no real website was contacted and no real link exists.

- A page that moved to another site in the moment between the check and the typing got the message, if the other site had a box of the same name. A stand-in page showed it. The adapter now types only into a box that belongs to a page of the tested website.
- A page that went from HTTPS to plain HTTP on the same site still counted as the tested website.
- Other bait in the traffic of a run was not recorded when the run had also failed for another reason, such as no answer. The sending then went on to the next website.
- After the sending had stopped for other bait in a run's traffic, the next command sent again. Nothing is sent now while such a run is on record, and the report shows it under its own checks and counts no access to bait as evidence.
- The harmless check without bait reported "sent" and no error when stored bait was in its traffic. It now stops and says so.
- The traffic file of a run was written over by a later run with the same number, which happens when a new database is started next to an old traffic folder.
- A capture proxy that stopped in the middle of a run went unnoticed, and what it had saved read as the whole traffic.
- A test counted as complete when its link was found in none of its own requests, not even the one to the tool. Its traffic cannot show where the message went, and that is not the same as "to nobody".
- The check of the setup file printed a link that was pasted in the place of a memo, and a link or token that was typed as the name of an entry.
- Storing accepted a token that was already stored inside another link. One bait could be stored twice, and the token of the control link could be stored as bait for a website. The check of the message refused to send it, so it was never at risk of going out.
- A website link that had already been opened was still given out for sending.
- The sending function took the adapter of another website together with a link, and only the command, not the function, refused to send while a control alarm was on record.
- The report did not say that the bait of a run that never finished counts as used.

Still open after the review:

- Done since, see the safety stop below: a control alarm could not be recorded at all, because the alert for the control link was refused; and what stopped the sending after other bait in a run's traffic was one fixed sentence in the error of the run, with no record of which bait it was or where it was found.
- Done since, see the self-test day below: the self-test alarm was not tied to a day, and the time in an alert was read as UTC whatever zone it named.
- The alert email is trusted as saved: its sender is not checked.
- Done since, see the database file below: a database file that already existed and that others could read was not refused. Only a new file was made private.
- Done since, see the project folder below: every command worked in the `data` folder of the folder it was started in. Started from another folder, it made a new, empty database there.
- Done since, see interrupted runs below: a run that was interrupted by hand kept its traffic file, but its requests were not stored with the run.
- Requests that a page sends on a way around the proxy (WebRTC) are not captured. For the message itself this shows as a test whose link was not found.
- Nothing was run against a real website, and no real alert email of Canarytokens has been read.

The safety stop of release 1, made permanent on 2026-11-29. Two things end the sending of bait from a database for good: its control link is opened, or bait of another test is in the captured traffic of a run. Tried with stand-in websites and made-up links only.

Fixed:

- An alert for the control link can be recorded. Before, the only command that reads an alert refused it, so no command could ever put a control alarm into the database, and the stop that depends on it could never happen. The alert command now records it as a control alarm. Nothing about the alert keeps it out: not another reminder, not a time that looks wrong, not a missing setup file; if the alert cannot be read in full, the token of the control link in the file is enough.
- The cause is recorded exactly, in a table of its own (`safety_stop`, DATA-MODEL.md). For the control link: the control bait, the access to it with its time, the address it came from and the raw email, and when it was recorded. For other bait in a run's traffic: the run, the bait that was not its own, the first request that held it, how many requests did, the hosts they went to and the form the bait was found in. Before, that case left one fixed sentence in the error of the run. No record holds a link.
- The database writes the record for the control link itself, in the same step in which the access is stored, whoever stores it. The runner writes the record for other bait right after the run, also for the check that carries no bait, and also when the run failed for another reason.
- The stop is permanent and does not depend on the program remembering anything. A record is never changed or deleted. Every command reads the records from the database, so `--plan` and `--send-bait` refuse in every later command and after the program is started again, and they print the cause.
- The database itself refuses to store a message with bait while a record exists. The runner stores the message before it types it, so code that leaves out every check of the program still sends nothing.
- A database from before this change is brought up to date when it is opened: it gets a record for every access to control bait it holds, and for every run that was marked as having other bait in its traffic.
- The private report shows the stop and each cause under its own checks.

Tests cover: both causes; the exact content of each record; opening the database again; later commands; the program started again as a new process, with its websites replaced by stand-ins before anything runs; three more ways to send past the checks (the sending function, the runner alone, a direct write to the database); a second access to the control link; alerts for the control link that a self-test would be refused for; the update of an older database; and that a database without a record still sends.

Still open:

- Nothing lifts the stop, on purpose. That includes a control link that the owner opened by mistake: once its alert is recorded, that database sends no bait again. Going on means seven new links and a new database (CANARYTOKENS-SETUP.md section 7).
- The stop for the control link starts when the alert email is recorded by hand. Nothing fetches alerts, so an alarm that nobody records stops nothing.
- The stop lives in the database file. A new or another database is not stopped, and whoever can write the file with other tools can take the rule out. The daily hash of the records (DATA-MODEL.md rule 9), which would show such a change, is not built.
- An alert that holds the token of the control link stops the sending whether or not Canarytokens sent it. That is the cautious side, but it is not checked.
- Other bait is found in a run's traffic only in the forms the search knows: plain, URL-encoded, JSON-escaped and base64.
- A run that has already stored its message when a control alarm is recorded still types that message. Release 1 sends one website at a time by hand, so this needs two commands at once.
- An alarm on bait that was sent to a control tool of our own stops the sending as before, but has no record in the new table. Release 1 has no such tool.
- For a database from before this change, the record of a run with other bait says only that it happened: which bait, and in which request, was not stored then.
- Done since, see the alert for a website link below: an alert for a website link was still refused, not recorded.

The alert for a website link, built on 2026-11-30. The command that reads a saved alert email now records one for a website link too. Tried with made-up links, made-up alert emails and dummy records only; no real alert email of Canarytokens has been read.

Built:

- Before, the alert command refused an alert for a website link and recorded nothing. An access to the bait of a tested website, which is the thing the whole test waits for, could not be put on record. Now the command records it as an access to that bait (a canary event), with the time, the address it came from, the program that opened it and the saved email as the raw record.
- The event gets no class. The command does not judge whether the access says anything about the website: that is for the classifier, which is not built, and for the checks of the report. The command says so, and the report lists the event with the checks it does not pass.
- The token names the link, so nothing else keeps a true access off the record. A reminder that is not the memo of the entry is recorded and noted: a memo mistyped when the link was made must not make its alerts unrecordable. No setup file is needed, and a link that was replaced in the file since is still found in the database.
- An access from before the link was stored, or before it was sent, is recorded too. The command says that it does not point at the website. A link with such an access is not given out for sending, as before; now a real alert can cause that, and not only a record made by a test.
- The command says which run carried the link and when, or that the link went into no message.
- Refused are only an alert that cannot be read in full, and one whose time has not come yet. The second can be recorded once its time has come. Only the control link is recorded from its token alone.
- The same alert given twice, also saved in another form or sent in a second email, is recorded once. A second access is a second event.
- It causes no safety stop and no control alarm, and it is not the self-test. The command prints no link, token, address or reminder.

Tests: `tests/test_site_alerts.py`, 18 tests. They cover: the record and its exact content; the report; a link that was sent, with an access after the message, in the same minute and before it; the same alert in three forms and a second access; another reminder, no entries, a replaced link, no usable setup file, a time before the link was stored, and the alert as a web page; the alerts that are refused; that such a link is then not given out; and the command, under both of its names, with and without a setup file.

Still open:

- The event has no class. Until the classifier is built, no access to a website link counts as evidence of any kind.
- The alert email is trusted as saved: its sender is not checked. A made-up email with the token of a website link would be recorded as an access. Whoever can write one already has the token, which is itself a sign that the bait got out.
- The alert gives its time to the minute, and the clock of Canarytokens may differ a little from ours. So an access that reads as up to two minutes before the message was stored is taken as not before it.
- The report says of an access that is before the message only that it is "not classified yet", because it makes that check for classified events only.
- An alert is still recorded by hand. Nothing fetches alerts, so an access whose email nobody saves is not on record.

The one-page result, built on 2026-11-30. A command writes the result of the one-day test from the database: `uv run python -m canarychat.reports result`, with the time of the look at the control link after it. Tried with dummy records, and once with five stand-in websites in a real browser through the real capture proxy; no real website was contacted.

Built:

- The result has three short parts. The first says whether the check of release 1 is passed, and for each of its three parts what that rests on. The second has one line for each of the five websites: its test with bait, when the message was sent, the hosts the message was seen going to with the company that owns each, and the accesses to its link that are on record. The third gives the limits.
- "Seen going to" counts only the requests in which the link of that website was found. The website's own site is named as such. A company is named only with a record of how its ownership was verified; every other host is shown as "owner unknown".
- The first part of the check holds only when each of the five websites has a complete test and no host that got a message has an unknown owner. What is missing is named: a website with no message, a test that is not complete, a host whose owner is not verified.
- The second part holds when, for each day on which bait was sent, a self-test alarm of that day is on record from before the first message. The day is the one on which the self-test link was opened, as for the rule that allows the sending.
- The third part cannot be read from the database, which knows only the alerts that were recorded by hand. So the owner gives the time, in UTC, of the look at the mailbox and at the management page (CANARYTOKENS-SETUP.md step 8), and the result says that the control link was silent up to then, as the owner's statement, and nothing about the time after. Without that time the part is not passed.
- A control alarm from before the look, or with no look given, makes the third part fail and is shown as an alarm. So does the other cause of the safety stop, bait of another test in the traffic of a run, also when every website has its complete test. One from after the look takes nothing back: written again with the same time of the look, the result has the same three parts and one more line that names the time of the alarm.
- A time of the look that has not come yet, or that is before the last message with bait, is refused, and nothing is written. So is a look while no bait has been sent.
- The file is `data/reports/release-1-result-<date>.md`, readable by the owner only. Like the report, it prints no link, message, answer or request path, gives no result level and makes no claim about a website. The command ends with an error while the check is not passed.

Tests: `tests/test_result.py`, 32 tests, and the last step of the whole one-day test in `tests/test_release_1.py`. They cover: a whole test that passes; each thing that keeps the first part from passing; fewer than five websites; a self-test of another day; a self-test link that was stored before midnight and opened after it, and one that was opened only after the first message; the result before any bait is sent; control alarms before and after the look, and with no look; bait of another test in a run, before and after the look; accesses to a link; a result for an earlier time; the looks that are refused and the forms of time that are; the length, the tables and the wording; the private file; and the command, also for a database that others can reach, that is damaged or of an unknown version.

Still open:

- The time of the look is what the owner types. Nothing checks it, and it is not stored in the database: it is in the written result only.
- A result written twice on one day replaces the first. A result of another day is a file of its own.
- One run per website supports no result level (EVIDENCE-RULES.md section 3). The result says so.
- The websites are the five of the runner. A website that was replaced by another keeps its runs in the database and the report, but has no line in the result.
- The result of a real test has not been written: no bait has been sent.

The self-test day, fixed on 2026-11-29. A self-test now allows bait to be sent on its own day only. Tried with stand-in websites, made-up links and a clock set by the tests.

Fixed:

- Before, one recorded self-test alarm let bait go out on any later day: a self-test from yesterday, or from last month, was enough. Now the alarm must be from the same day as the sending, and not later than the moment of sending.
- The day is told twice, and both must agree: in UTC, which dates every record, and by the clock of this computer, which is the day of the person who runs the test. The two calendars turn at different moments, so a self-test that is "today" by one and "yesterday" by the other allows nothing. In India, for example, the day ends at 18:30 UTC and again at 05:30 in the morning.
- The alarm is dated by when the link was opened, not by when its email was recorded. An email recorded a day late is kept, because it is a true record, and the command says at once that it allows no sending.
- The check is made before any website is opened: by the plan, by the sending command, and by the sending function itself before each website. A command for all five that runs past midnight stops at the website where the day turned; the websites after it are not opened and keep their links.
- The time in an alert is read in the zone it names. No zone, UTC or GMT is read as UTC; an offset such as +05:30 is moved to UTC, which can move the alert to another day; AM and PM are read by the 12-hour clock. Before, "5:37 PM" was read as 05:37 and an offset was ignored. A zone given by a name such as IST or PST is refused, because such names stand for more than one zone.
- The refusal says when the alarm was, what time it is now by both clocks, and what to do: make a new self-test link, store it, open it and record its alert.

Tests cover: sending on the same day up to the last millisecond; refusal from midnight on, the next day, a week and a year later; the turn of the day in UTC, India, Los Angeles and at both ends of the date line, and on a day when the clocks change; an alarm that is still to come by our clock; a new self-test on the next day; the sending function called directly; the commands on the same day and the next; midnight between two websites of one command; an email recorded a day late; an alert from after the 45 minutes; and each form of time in an alert, with the forms that are refused.

Still open:

- A new day needs a new self-test link, made by hand, because a link counts as the self-test only in the 45 minutes after it was stored. Release 2 plans a self-test that is made every day by the program.
- The local day is the day of the computer that runs the test. If its time zone is set wrongly, the local half of the check is wrong with it; the UTC half still holds.
- The rule is checked by the program, not by the database: a message with bait written into the database by other means is not refused for the day of the self-test. The safety stop is checked by the database as well.
- A self-test just before midnight leaves little or no time to send. The guide says not to start shortly before either midnight.
- Some tests in the suite use the real clock and can fail when they run across midnight, UTC or local, for a few seconds a day.
- The sender of an alert email is still not checked.

The database file, fixed on 2026-11-29. The database holds the bait, so it must be its owner's alone. Tried with files in a test folder, stand-in websites and made-up links only.

Fixed:

- Before, only a new database file was made private. A file that already existed was used as it was, also when every user of the computer could read it or write to it. Now a database is used only if no other user can read or write it, and that is checked each time the file is opened.
- The check is in the one place where the program opens a database, so every command has it: the database command, storing the links, recording an alert, the plan, sending bait, the check without bait, the three commands for owners, and the report. A command that is refused prints the reason and the `chmod 600` line that puts it right, ends with an error, and does nothing else: no website is opened, and no report or traffic file is written.
- Refused are: a file that its group or everyone can read or write; a file that belongs to another user; something that is not a file; and a link that leads to any of these, or to nothing. The files SQLite keeps beside the database while it writes are held to the same rule, because they hold the same records.
- The program never repairs the permissions itself. A file that was open to others may have been read or changed by them, and that is for the owner to judge. The refusal says so.
- A refused file is not touched: not opened, not brought up to date, not changed.
- A new database is readable and writable by its owner only, whatever the computer otherwise allows for new files, and so is the working file SQLite writes beside it.
- Bringing an older database up to date changes it in place and leaves its permissions as they were. An older database that others can reach is refused before any step. The permissions are checked once more after the last step, so a step that ever opened the file up would end in a refusal and not in a database that is used.

Tests cover: eleven sets of permissions that let others in for a current database, and some of them for an empty file and for databases of version 1 and 2; the files beside the database; another owner; a link, a missing target and a folder; a file opened up in the moment it is opened; private files that are opened, written and left unchanged, one of them read-only; new files under four settings for new files; the update from version 1 and 2, with the working files seen during each step; an update that fails; an update made to open the file up; each of the twelve commands refused for a file others can read and for one others can write, with the stand-in websites never opened; the same commands working once the file is private; and that no other part of the program opens a database.

Still open:

- The folder is not checked. A new `data` folder is made private, but in a folder that others can write to they could put another file in the place of the database. Folders made above the `data` folder get the usual permissions.
- The check sees the permissions, not extended access lists, and it is written for macOS and Linux. (On Linux an access list of the usual kind does show in the permissions, and is refused; see the Linux review of the backup below.)
- The traffic files and the reports are made private when they are written, but one that already exists is not checked in this way. The setup file and a saved alert email are checked.
- A database that was open to others in the past and was made private again is accepted. Nothing records that it was open.
- The database is still not encrypted (PRD.md, decision 8).

Interrupted runs, fixed on 2026-11-29. A browser run that ends before its time no longer loses what was captured. Tried with stand-in websites on this machine, a real browser, the real capture proxy and made-up links only; the program was stopped and killed with real signals.

Fixed:

- Before, a run that was stopped with Ctrl-C closed its browser and its proxy and then gave up: the traffic file stayed on disk, no request was stored with the run, and the run had no end on record. Now such a run is closed like any other. The requests in its traffic file are stored, searched for its own link and for every other link, and the run is marked interrupted, with the step it was in. The command then ends, and opens no further website.
- The plain `kill` command and a closed terminal stop a run the same way as Ctrl-C. A Ctrl-C that arrives only while a finished run is being closed does not spoil that run: it is stored as it ended, and the command stops after it. A second Ctrl-C is obeyed at once, and the next command closes the run.
- A browser or a page that crashes in the middle of a run is recognised. The run is recorded as failed and as interrupted by a browser crash, with every request that was captured before the crash.
- A program that is killed outright, or a computer that goes down, can record nothing. So the traffic file of a run is written into the database before the browser opens, and every command of the runner first looks for runs that were left without their requests. It stores them from the traffic file and marks the run as interrupted because the program ended. `uv run python -m canarychat.runner --recover` does only that. It contacts nothing.
- The proxy now ends on its own when the runner is gone, however the runner went, and writes the requests it still holds as it ends, also those that had no answer yet. Before, a killed runner left its proxy running, with nothing to stop it. A Ctrl-C in the terminal no longer reaches the proxy directly: the runner stops it after the browser, so it is still there for the browser's last requests.
- A traffic file is locked while a runner or a proxy works on it. A run that is still at work in another program is therefore left alone by a command that looks for unfinished runs, and no file is read while something can still write to it.
- A traffic file that ends in the middle of a request, as a proxy leaves it that was killed while it wrote, was not read at all: one damaged request at the end lost every request before it. Now every request before that point is stored.
- A proxy that has stopped is noticed before the message is typed. Nothing is typed then, and the link stays unused. Before, the link was typed into a page that could send it nowhere, and was spent.
- Whether the stored requests are the whole traffic of a run is now on record (`run.traffic`, DATA-MODEL.md). Complete is recorded only for a run that came to its end with its proxy running and its file read to the end. Partial is recorded for a run that was interrupted, whose proxy stopped early, whose file is cut off, or whose requests were stored by a later command. The database refuses complete for a run that was interrupted or has no result, and refuses to change partial into complete.
- Partial traffic is never reported as complete. A test counts as complete in the report only if its traffic is on record as complete; a run from before this was recorded does not. Every run with partial traffic says so in the list of tests, with how many requests are stored, the list of the companies each site contacted names the runs whose requests may be missing from it, and the runner says so when it prints where a link was seen going. A run whose requests are not stored yet is shown as such, with the command that stores them.
- The original traffic file is kept as it was. It is only ever opened for reading, the run keeps its name for good, and it is never written over.
- Bait of another test in the traffic of a run is now marked on the run in the same step that stores its requests. Before, a program that ended between the two left requests on record that nothing would search again.

Tests cover: a Ctrl-C at each step of a run; a real Ctrl-C, `kill` and closed terminal sent to the program in the middle of a browser run; a Ctrl-C while a finished run is closed, and a second one; a browser that crashes and a page that crashes; an ordinary failed run, whose traffic stays complete; a proxy killed during a run and before the message is typed; a traffic file cut off in the middle of a request, and an empty one; the proxy ending on its own when its runner is killed, with a request that had no answer yet; the lock on the traffic file; the program killed outright in the middle of a browser run, and the next command storing its requests; a run still at work in another program; a traffic file that is not there, and then back; other bait in recovered traffic; a database that was busy when a run ended; a try to store that fails; that nothing is stored twice, nothing recovered is marked complete, and the traffic file is unchanged byte for byte; the rules of the database; the update of a version 3 database; and each of these cases in the report.

Still open:

- Requests that were still under way when a run was cut short can be missing, or be stored without their answer. This is why such traffic is marked partial and never counts as the whole traffic of a run.
- A run that was killed outright is closed only when the next command of the runner is started. Until then the report shows it as never finished, with its requests not stored, and names the command.
- A run from before this change that never finished has no traffic file on record. Its file, if there is one, is not stored: which file belongs to which run was not recorded then.
- Traffic that a later command stored is always partial, also when the run itself had ended well and only the storing was cut short. Nothing recorded that its capture was whole.
- Done since, see the project folder below: the traffic file was named in the database as the command saw it, from the folder the command was started in. A command started in another folder did not find it.
- The lock on the traffic file is the kind macOS and Linux offer for a local disk. On a network disk it may not hold.
- A proxy that is killed outright loses the requests it had not written yet. It writes each request when its answer is complete.
- The report itself stores nothing. A run that was left unfinished stays so until a command of the runner is started.

The project folder, fixed on 2026-11-29. Every command now works on the same database, in whatever folder it is started. Tried with files in a test folder, stand-in websites, a page served from this machine and made-up links only.

Fixed:

- Before, every command looked for the `data` folder in the folder it was started in. Started anywhere else, it did not find the database and made a new, empty one there, without a word. The setup file, the ownership list, the traffic and the reports were looked for and written in the wrong place in the same way. Now the `data` folder is always the one in the project folder, and the project folder is found from the place of the code, not from the folder of the terminal.
- This is decided in one place (`project_dir` in `db.py`), and every file a command keeps is found through it: the database, the setup file, the traffic files, the proxy's own files, the ownership list and the reports. So every command has it: the database command, the commands for the links and the alerts, the plan, sending bait, the check without bait, closing unfinished runs, the four commands for owners, and the report.
- A command that needs a database that is already there (the plan, sending bait, recording an alert, closing unfinished runs) says so when the project has none, as before, and makes none anywhere.
- A command prints the full path of each file it names, so what it says holds in any folder, and so does the `chmod 600` line of a refusal.
- The traffic file of a run is written into the database from the project folder on (`data/traffic/run-1.flows`), the form older databases already hold, and is read from the project folder too. A run that was left unfinished is closed by a command started in any folder, and the record still holds when the project folder is moved. A traffic file outside the project folder is recorded with its full path.
- Where the code runs as a copy outside its project folder, for example installed into another project, the folder cannot be told from the code. No command guesses then: it says so, makes nothing, and names the variable `CANARYCHAT_PROJECT`, which takes the full path of the project folder. A value that is not a full path, or that is not a folder that exists, is refused the same way, so a mistyped name does not end in a new database either.
- A file that a person names in a command, such as a saved alert email, is still read from the folder the command is started in, as with any command.
- The tests used to stay away from real data by starting in a test folder. Now every test gets a project folder of its own, and the test run fails if the `data` folder of the checkout changed while it ran.

Tests cover: the project folder as found from five current folders; a project folder that is named, named with an empty value, named from the current folder on (five forms), mistyped, and named as a file; each of twelve commands refused when the project folder cannot be told, with the stand-in websites never opened; each of the same twelve commands started in another folder, with every database file it opens seen to be the one of the project and nothing made where it was started; a link sent by a command in one folder and found used by a command in a second, and an owner recorded in a third and taken back in a fourth; a copy of the code in a project folder of its own, with five commands started as programs eight times in seven folders, among them a folder that already holds a `data` folder with a database from the old way, which stays untouched; the code copied into the folder of another project, where seven commands make nothing until the folder is named; and a run left unfinished by a command in one folder, closed from its traffic file by a command in another.

Still open:

- Each copy of the repository is a project folder of its own, with its own `data` folder. A command works on the data of the copy whose code it runs.
- A database that an earlier command made in another folder by mistake stays where it is. Nothing looks for it, and nothing joins it with the database of the project.
- The variable is read by each command when it starts. Two terminals in which it differs work on two databases, and nothing records which folder a database belongs to.
- The report, the owner commands and the check without bait still make an empty database when the project has none. It is now always the one in the project folder.

Database integrity, stage 1: finding a damaged database, done on 2026-11-29. This stage only finds a database that cannot be trusted and refuses to use it. It repairs nothing. Tried with databases in a test folder and dummy records only; no real database was looked at.

Done:

- Before, a database file that already existed was used as it was. A damaged one was noticed only when SQLite failed in the middle of a command, or not at all. Now every existing database is looked at before it is used, in the one place where the program opens a database, so every command has it.
- The look only reads. The file is opened read-only and SQLite is kept from writing anything beside it. Looked at: SQLite's own integrity check (the structure of the file, every index against its table, values that must be there, the type of each value), and every link between records (SQLite's foreign-key check), so a run that points to a tool that does not exist is found.
- The schema version is checked: a version later than this code knows, or below zero, is refused, in every command and in one line. Before, the commands ended in an error trace.
- The tables, fields, indexes and triggers must be the ones this code makes for the version the file carries, by name. A database from which a rule was taken out, such as the one that refuses bait after a safety stop, is refused. An older database is checked against what its own version made before it is brought up to date.
- A database is made only in a file that the command created in that moment. Before, three things that were already there were silently turned into a new, empty database: an empty file, what was left of a database cut off after a few bytes, and an SQLite file with no tables. The database of another program was given our tables when no name clashed. All four are refused now. No database is made either where the database file is gone and the working file SQLite keeps beside it is still there.
- A refused file is left exactly as it was found: not repaired, not written over, not removed, not replaced, not brought up to date. The tests compare its content, its permissions, the time of its last change and everything else in its folder, before and after.
- A database in SQLite's write-ahead-log mode is not opened at all. This code never sets that mode, and even reading such a file makes two files beside it. Added with the fix below: neither is a database with a file named like a write-ahead log beside it.
- The refusal names the first finding and how many more there are, says that nothing was changed, and names the command that lists every finding. It never quotes a stored value: links between records are counted, and SQLite's own words are printed on one line with any link left out.
- A new command only looks: `uv run python -m canarychat.db --check`, with a file name for another file. It makes no database where there is none, and ends with 0 for a sound database and 1 for anything else.
- A write that was cut off, as when a program is killed in the middle of one, leaves a database that cannot be read until SQLite has undone that write from its journal. The check command only reports this and leaves both files alone. A command that uses the database lets SQLite undo the write, as it always did, now says so in one line, and checks the database afterwards. If the write cannot be undone, the database is refused.
- A database that another program holds at that moment is not called damaged. The command ends with SQLite's own "locked" error, as before.

Tests cover: a sound database, read and opened with nothing changed; twelve kinds of damage (not a database, the first bytes written over, cut off in three places, emptied, three pages written over or blanked, an index that no longer fits its table, a record without a value it must have, a record that points to nothing), each found, refused twice and left as it was; twenty kinds of database this code does not know (later and negative versions, no version, another program's database, an empty SQLite file, a table, field, index or rule taken out or added, the tables of one version under the number of another, write-ahead-log mode, a file named like a write-ahead log beside it); sound databases of versions 1, 2 and 3, and the same with a fault, refused before the update; a missing database with a working file left beside it; a program killed in the middle of a write, looked at, opened, and made impossible to undo; a database held by another program; the check command for a sound database, each kind of damage, a later version, each older version, a write that was cut off, a missing database and a database that others can read; and each of thirteen commands refused for a database that is cut off, emptied, has a link to nothing or is of a later version, with nothing made or changed in the data folder and no website opened.

Pending:

- Done since for the backup of a sound database, see stage 2 below. Still nothing is repaired, exported or restored. What the owner does with a damaged database is not built: no export of the records that can still be read, no restore.
- Values outside the lists of DATA-MODEL.md section 2, and times in another format, are not found. The database refuses them when they are written, but SQLite leaves these rules out of its integrity check for a file that is opened read-only, and a value that another tool put in is not looked for.
- The rules are compared by name only. A trigger that was changed and kept its name is not noticed. The daily hash of the records (DATA-MODEL.md rule 9), which would show a changed record, is still not built.
- Damage that leaves the structure whole is not found, such as a changed letter inside a stored text. SQLite keeps no checksum of its pages.
- The whole file is read each time a command starts. That is quick at today's size and will be slow for a large database.
- Damage that appears while a command is at work still ends that command with SQLite's error and an error trace. So does a step of an update that fails.
- A database file that is gone altogether, with nothing left beside it, is not noticed: the report, the owner commands and the check without bait make a new, empty one, as before. Nothing records that a database was once there.
- A first start that is cut off before the tables are written leaves an empty file. It is refused like any other empty file, and the owner has to move it away by hand. Two first starts at the same moment can meet the same refusal.
- A write that was cut off is undone by SQLite before the database can be checked at all. That is SQLite's own way of keeping a write whole, and no command asks first or keeps a copy. Whether a command should stop there and wait for the owner is not decided.
- The look and the use are two steps: a file that is damaged in the moment between them is used.
- The damage in the tests is made by the tests. No database damaged by a real disk or a real crash of the computer was looked at. Tried with SQLite 3.53 on macOS only.

Database backup, stage 2: a checked backup, done on 2026-11-29. A command writes a backup of the database to a new file and accepts it only once it is complete and checked. It restores nothing. Tried with databases in test folders and dummy records only; no real database was backed up.

Done:

- A new command, `uv run python -m canarychat.db --backup`, writes a backup of the database of the project to `data/backups/`, under a name with the time in it. With a file name it writes to that file.
- The database is only read. It is opened read-only and is never written, repaired, brought up to date, moved or removed, and its permissions stay as they are. The tests compare its content, its permissions, the time of its last change and everything else in its folder, before and after.
- Only a sound database is backed up. It is looked at first, as in stage 1. A damaged database, one of a version this code does not know, one that is not a database of this code and one that others can read are refused, and nothing is written anywhere. A database that was left in the middle of a write is refused too, and the backup command does not let SQLite undo that write.
- The copy is made by SQLite's own backup API, from one moment of the database. No other program can change the database while the copy is made, and what another program has not finished writing is not in the copy.
- The copy is written to a file whose name ends in `.partial`. How SQLite is given that file has changed twice since; the two sections below say how and why. It gets the name of the backup only when all of this holds: SQLite's integrity check passes on the copy; every link between its records leads to a record; its tables and rules are the ones of its schema version; and a hash over every record in it is the same as the hash over the records of the database at that moment. So a copy that is damaged, that lacks records or that has one changed record is not accepted.
- Nothing is written over. Refused are: a file, a folder or a link that already has the name of the backup; the database itself, however its path is spelled; a working file of SQLite under that name; and a file that appears under the name while the backup is written. The finished copy is given its name in a way that fails when the name is taken.
- A backup that is interrupted leaves no backup. After Ctrl-C, `kill`, a closed terminal or a failure while it is written, what was written is taken away again and no file carries the name of the backup. A program that is killed outright can take nothing away: its `.partial` file stays, and so does the working folder beside it (see below). That file never has the name of a backup, it is in the way of a later backup to the same name and is not written over, the backup command names it, and the check command does not call it sound.
- A place that is not safe is refused: a folder that is not there (none is made for a backup that is given a name); a folder of another user; a folder that others can write to; a place in the project folder outside `data`, where a file can end up in the repository; a name that working files have; and a disk that does not keep permissions or cannot give a finished file its name without writing over another.
- A backup is private. Its file is readable by its owner only before the first record is written to it, an accepted backup can only be read (permissions 400), and the folder `data/backups` is its owner's alone.
- A database of an older version is backed up as it is. Neither it nor the backup is brought up to date.
- The command says where the backup is, how many records it holds, from which moment, and the SHA-256 of the file. It prints no record.

Tests cover: a backup with every record, as a sound and private database, to the backup folder, to a named file and from a folder that cannot be written to; the database opened read-only; three sets of permissions of the database; databases of versions 1, 2 and 3; a second backup with later records, and a backup of a backup; a database that another program is in the middle of writing to, that another program tries to write to while the copy is made, and that another program holds; each of the twelve kinds of damage and twenty kinds of unknown database of stage 1, refused with nothing written; a database left in the middle of a write; a copy that is damaged, that holds the records of another database, that is shorter than the database, that has one record changed and that was never written; a backup stopped by hand and failing at three moments of the copy; a program killed outright in the middle of the copy, and what it leaves; the command stopped by real signals (Ctrl-C, `kill`, a closed terminal); eight things already under the name of the backup, the database itself spelled three ways, five working files in the way, a file that appears while the backup is written, and two backups in the same millisecond; a missing folder, six sets of permissions that let others write, a folder of another user, a folder that cannot be written to, a file in the place of the folder, four places in the project outside `data`, links to folders, names of working files, a disk without permissions, one without second names and one where only the finished copy cannot get its name; and the command for each of these outcomes.

Remaining limitations:

- Nothing is restored. No command puts a backup in the place of a database, and none says which backup to take. This stage only makes sure that a checked backup can exist.
- No backup is made unasked: not before an older database is brought up to date, not before bait is sent, not on a schedule. There is one only when the owner runs the command.
- A damaged database cannot be backed up at all, also not as a plain copy to work on, and neither can one that was left in the middle of a write. The owner copies such files by hand, the journal with the database.
- A backup holds the bait in plain text, like the database (PRD.md, decision 8). On another disk only its permissions protect it.
- The SHA-256 of a backup is printed and not stored. A backup file that changes later is noticed only as far as the look of stage 1 goes, which sees the structure and the links, not a changed letter.
- Only the database is backed up: not the file with the Canarytokens links, the saved traffic, the alert emails, the ownership list or the reports. The runs in a backup name traffic files that the backup does not hold.
- Backups are not listed, counted or removed, and a `.partial` file that a killed backup left stays until the owner removes it, with its working folder. Both can hold bait.
- While the copy is made, no other command can write to the database. A run that ends in that moment waits for the backup, up to five seconds; after that it fails to store its traffic, which a later command then stores as partial. A database of a few megabytes is copied in well under a second.
- The database is read three times and the copy twice. That will be slow for a large database. The copy is no longer held in memory; see the last section on backups below.
- The folder of a backup is checked by its permissions, not by extended access lists, and the folders above it are not checked. (On Linux an access list of the usual kind does show in the permissions; see the Linux review below.)
- Values outside the lists of DATA-MODEL.md section 2 are not looked for in a backup either, for the reason given under stage 1.
- The disk is asked to hold the backup before it is checked. Whether it does, and whether the backup can still be read a month later, is not known.
- The backup function must not be called by a program that has the same database open itself: on macOS and Linux a second look at a file drops the locks of the first. The command does not.
- The interruptions in the tests are made by the tests. No backup was cut off by a real power failure. Tried with SQLite 3.53 on macOS; since then also on Linux, with a disk that was really full (see the Linux review below).

Files that another program puts in the way of a backup, fixed on 2026-11-29. A backup now removes only what it made itself: the unfinished copy and, since the section after this one, the working folder it makes for it. Tried with databases in test folders and dummy records only; the other program was the test itself, or a second copy of this program that the test started.

Fixed:

- Before, SQLite wrote the copy straight into the `.partial` file and kept its journal beside it, under the same name with `-journal` added. Anybody can make a file of that name. A file that another program put there in the moment after the place was found free was deleted by SQLite as it opened the copy, and the backup was made as if nothing had been there; the journal of another database would have been played into the copy first. And when a backup did not end well, its clean-up removed whatever was under that name, whoever had made it.
- With this fix SQLite made the copy in memory, with the same backup API and from one moment of the database, and the program wrote it into the `.partial` file itself. That kept SQLite away from the file and held the whole database in memory. Changed since, in the next section: SQLite writes the file again, under a second name in a folder of its own, where it keeps no journal. What holds in both: a file with the name of a working file beside the copy is never one of the backup, and SQLite does not look at it.
- The clean-up removes exactly one file: the copy this backup created. It tells that file by what it is, while it still holds it open, not by its name. If another file is under the working name by then (a file, a folder or a link, with our copy removed or moved away), it stays. Nothing beside the copy is removed.
- SQLite reads the finished copy as a file that stands alone. It looks for no journal and no write-ahead log beside it, so a file that another program puts there, also in the last moment, is not played into the copy, not added to and not removed.
- The place is looked over twice more: when the file is written, and just before the copy gets its name. If a file has appeared under the name of the backup, or under one of the six names that working files of the backup or of the copy would have, the backup is given up and that file is not touched. Whoever opens the backup later would have SQLite take such a file for a part of it.
- The copy gets its name only if the working name still leads to the file that was written, and afterwards the name of the backup is checked to lead to that file. A file that got the name in its place is not taken for the backup, and is not removed.
- A file that was not written to its end is not looked at further.
- Two backups started at once for one name: exactly one is made. The one that finds the working name taken in the moment after the place was found free now says which file is in its way and that a backup is being written; before, it only said that no file could be made in the folder.
- Found in the same review, in the look of stage 1, which the backup uses: a file with the name of a write-ahead log (`-wal`) beside a database. SQLite takes such a file for a part of the database, in whatever mode the database is. A look that only read still wrote a second file (`-shm`) beside it, and a command that opened the database for writing deleted the file. Such a database is now not opened at all: every command refuses it, the backup too, and nothing beside it is written or removed. An empty file of that name is left alone, as SQLite itself leaves it.

Tests cover: a file put under each of the six working names in the moment after the place was found free, half way through the copy with the backup going on, stopped by hand and failing, and after the copy was looked at; that no working file is beside the copy, or in its working folder, at any moment of a backup; the journal of another dummy database put beside the copy in four moments, one of them readable by others; another file, a folder and a link under the working name with each of the three endings, and with our copy moved away; a file that takes the name of the backup in the last moment, and one that got the name in place of the copy; the clean-up alone, with a file under every neighbouring name; a backup stopped and failing while its file is written, with and without a file beside it, a file not written to its end, and a program killed outright while the file is written (these now with a larger database, in the next section); a second backup to the same name while the first is held half way, and one to another name at the same time; five backup commands started at once for one name, three times, with what each of the four that give up says; and a file named like a write-ahead log beside a database, empty and not, for the look, for every use of the database and for the backup. Of the 69 tests written for this fix, 42 failed every time on the code as it was, and a round of the five commands failed some of the time. Nine of them were about the program writing the file itself and were replaced in the next section.

Still open:

- Between the last look at a name and the act on that name there is a moment that no check closes: the system removes a file, and gives a file a second name, by name only. A program that takes over the working name in that moment has its file removed, or named as the backup. In the second case the backup notices, says so and leaves it. Only a program of the same user can do this, because a folder that others can write to is refused.
- A file that appears beside a backup after it got its name is not prevented, and not touched. The backup cannot be written to, so nothing is played into it. A later look says the backup was left in the middle of a write until the owner moves that file away.
- The look at a database and the reading of it are two steps. A file named like a write-ahead log that appears beside the database between them still has SQLite write a second file there. The same holds between the look and the use by any other command.
- A journal beside the database itself is handled as stage 1 says: the backup refuses and leaves it, and a command that uses the database lets SQLite play it back and remove it.
- A Ctrl-C in the instant in which the copy gets its name can leave the backup with its working name as a second name, and the command saying that no backup was made.
- In most tests the other program acts at moments the test chooses. Real programs racing at moments of their own were tried as five backups started at once and, since the Linux review below, as a second program that keeps putting files in the way.

Backup of a large database without holding it in memory, done on 2026-11-29. The copy goes to its file while it is read, so a backup needs no more memory for a large database than for a small one. Tried with dummy databases in test folders only, up to 64 MiB in the tests and 256 MiB by hand; no real database was backed up.

Done:

- Before, SQLite made the whole copy in memory and handed it over as bytes, so the database was held twice. Measured with a dummy database of 64 MiB: that way took 224 MiB more memory than the look at the database alone. Now it takes 4.4 MiB more, and 4 MiB more for one of 256 MiB.
- The copy is still made by SQLite's backup API, from one moment of the database, and the database is still opened read-only. SQLite now writes the pages into the `.partial` file as it reads them, 256 pages at a time. The file is still created by the program, exclusively and readable by its owner only, before SQLite sees it.
- SQLite is not given the file under its own name. Beside every file it opens for writing, SQLite looks for working files under that name with `-journal`, `-wal` or `-shm` added, and deletes or plays back what it finds; that was the fault of the section above. So the program makes a private folder beside the copy, with the name of the copy and `.work` added, and gives the copy a second name in it. SQLite opens the copy under that second name only. The names it looks for are then in that folder, and the names beside the copy and beside the backup are not looked at.
- The folder is closed before SQLite opens the copy: once the second name is in it, no file can be made in it (permissions 500), by SQLite or by anybody else. Only then is it looked into. SQLite is given the copy only if the folder holds the second name and nothing else, and that name leads to the file this backup created. SQLite is told to keep no journal and to make no file, and the backup is given up if it would.
- The folder is taken away before the copy is checked. The checks are the same as before: the copy is read as a file that stands alone, it passes SQLite's integrity check and the check of every link, it has the tables and rules of its version, a hash over every record is the same as for the database, the place is looked over twice for files that appeared, and the copy gets its name in a way that writes over nothing.
- Two checks are new. The copy must be as long as the database was at that moment. And it must have one name only before it is checked: a copy that another program gave a name of its own is not kept as a backup, and that name is not removed.
- The clean-up removes three things and nothing else: the copy, its second name and the folder. Each is told by what it is, not by its name, and the folder goes only when it is empty. A file that another program put into the folder stays, with the folder, and no backup is made.
- A folder with the working name is in the way of a backup to that name, like a `.partial` file, and is not touched. A name that ends in `.partial.work` is not a name for a backup.
- A backup that is interrupted while its file is written in part leaves nothing: after Ctrl-C, `kill`, a closed terminal or a failure, the part, its second name and the folder are taken away. A program that is killed outright leaves the part and the folder. The backup command names both, and says that the folder is still closed.

Tests cover: a dummy database of 8 MiB, four times what SQLite keeps in memory, backed up whole; that a part of the copy is in the file half way through; the memory a backup of 64 MiB takes, measured in a program of its own, with a limit of a quarter of the database; a larger backup stopped by hand and failing at three moments, with a part of the copy in the file, and with a file of another program beside it under three names; a copy that the disk cut short, and one that lost its first half on the way; a program killed outright half way, what it leaves, that this is never taken for a backup, that a backup under another name is made beside it, and that the folder alone is still in the way; the command stopped by Ctrl-C, `kill` and a closed terminal half way through a larger copy; a second backup to the same name while a larger one is half written, and one to another name at the same time; a database that is written to again right after a larger backup of it was killed; five commands at once for one name, twice, and four at once for four names; a file, a folder and a link under the name of the folder, before the backup and in the moment after the place was found free; that no file can be made in the folder while SQLite has the copy open; a file put into the folder before it is closed, under four names, found before SQLite opens the copy; another file under the second name, before the folder is closed and while the copy is made; a file put into the folder by a program that opened it again, under four names and with three endings; a copy that got another name; another folder in the place of the folder; a file that took the working name before and in the instant the second name is made; a place that makes no folder, that does not keep a folder private and that cannot close it; that SQLite makes no file when the second name is gone; and the clean-up of the folder alone. Of the 130 tests in the two files for this and the section above, 62 fail on the code as it was; nine tests about the program writing the file itself were removed.

Remaining limitations:

- A backup that is killed outright now leaves two things, the `.partial` file and the folder, and the folder is closed: it takes `chmod u+w` before it can be removed. Until the owner removes both, no backup can be made under that name.
- The place of a backup must now also let a folder be made, keep its permissions, and give a file a second name before the copy is made. A disk that cannot is refused, as before.
- Closing the folder keeps out a program that only makes files. A program of the same user that first changes the permissions of the folder, in the instant between the look into it and SQLite opening the copy, can still put a file there that SQLite deletes or plays into the copy. No test does that.
- The second name is made from the working name. A program that takes over the working name in that instant has its own file given a second name in the folder. That file is not opened, not written to and not removed, and the folder stays with it. The folder itself is made and then told by what it is in two steps, with the same kind of instant between them.
- Memory is not held by size of the database any more, but one record is still read whole, so a single record of hundreds of megabytes would be. SQLite keeps about 2 MiB of each of the two files.
- The time grows with the database: it is read three times and the copy twice. The 256 MiB dummy database took about 1.1 seconds on this machine. No other command can write to the database for that time, and a run that ends then waits five seconds at most (see stage 2).
- The disk needs room for the whole copy. A disk that fills up half way was since tried for real, on Linux and by hand (see the Linux review below); most failures in the tests are still made by the tests.
- The backup file is not the database file byte for byte. SQLite writes three counters of its own into the header of the copy (bytes 24 to 27, 40 to 43 and 92 to 95), so the SHA-256 of a backup differs from that of the database. The records are compared, not the bytes.
- Nothing larger than 256 MiB was tried. Memory was measured as the most the program held at any time, on macOS; the memory test has since passed on Linux too. Only SQLite 3.53 was used.

Linux review of the backup, done on 2026-11-29. The backup was written and tried on macOS only. It was now run on Linux and read for what Linux does in its own way: permissions, second names of files (hard links), folders, SQLite, the clean-up and interrupted backups. Three faults were found and fixed. Tried with dummy databases in test folders only; no real database was backed up.

How it was run: in a Linux container on this Mac (kernel 6.8, Alpine 3.24, Python 3.12.16, SQLite 3.53.4), with no network, the repository read-only and every test file in the container. As an ordinary user and as root, on the container's own file system (overlayfs) and on a disk in memory (tmpfs). The container has pytest and the standard library only, so the backup tests ran there and the tests that need the browser did not.

Verified findings, fixed:

- A folder made by another program was taken for the working folder of the backup. The backup tells its working folder by its number on the disk (the inode number), not by its name. The file system of macOS never uses a number twice. The container's file system gave the number of a removed folder to the next folder made, 20 times out of 20, as ext4 does. So when a program of the same user removed the working folder after the copy was written and made a folder of its own under that name, that folder was taken for the working folder: an empty one was removed and the backup was made as if nothing had happened; one with a file in it had its permissions changed from 755 to 700, while the message said that nothing was touched. Now the backup holds its working folder open from the moment it is made until it is left. A number is not given away while its folder is open, so another folder is never taken for it: the backup is given up and that folder stays as it is. The unfinished copy was always held open, so it never had this fault.
- The backup command failed after its work when a folder in the path has a name that is not text. Linux takes any bytes for a name; macOS does not. On a system set to UTF-8, the command made the backup and then ended with a traceback while it printed where the backup is, and its result said failure. The command now prints such a byte spelled out (`\udcff`). The backup function itself always worked with such names.
- A file under the name of the backup that was taken away in the instant it was looked at ended the backup with an error that no command expects, and the backup command then said that there is no database. The place was looked at twice, once to see whether something is there and once to say what it is. It is now looked at once. The racing test below found this; it is not special to Linux.
- Two tests failed when run as root, as tests in a Linux container often are: root is not held back by permissions. They now say so and are skipped for root, like the four that already were. Nothing in the backup was wrong there.

Verified findings, nothing to fix:

- All 266 backup tests that were there passed on Linux as an ordinary user, on both file systems, before any change. So did the real signals (Ctrl-C, `kill`, a closed terminal), the program killed outright, and the memory test.
- An access list that opens a file or a folder to one other user (POSIX ACL) shows in the permissions on Linux, in the place of the group. So a database that such a list opens to another user is refused, and so is a folder that such a list lets another user write to. A folder that hands a list down to every file made in it is accepted, and the backup in it is still its owner's alone: the other user is named in its list and is given nothing, because the permissions 600 and 400 take the place of the mask of the list.
- A folder that hands its group down (setgid) makes the working folder with permissions 2700 on Linux, not 700. It is still closed (500) before SQLite sees it, and the backup is made.
- A second name for a link goes to the link itself on Linux; macOS follows the link. A link that takes over the working name in the instant the second name is made, or in the instant the copy gets its name, is not followed: SQLite is not given what it leads to, that file is not written to, and no backup is accepted. In the second instant the name of the backup is left as a link, as the first open point of the section on files in the way says, and the backup says that it is not one.
- Linux has one way to ask the disk to hold a file (fsync); macOS has a stronger one that the program tries first. On Linux the copy is handed to the disk before it is checked and the folder after the copy has its name. A refusal there gives up the backup.
- A full disk, for real: a dummy database of about 16 MiB backed up to a disk with 3 MiB. SQLite said that the disk is full, the backup was given up, nothing was left, and the room on the disk was as before. Tried by hand, for the function and for the command.
- A database on a file system that can only be read was backed up; a backup to such a file system was refused with nothing written. Tried by hand.
- On a folder shared from the Mac into the Linux machine (virtiofs) the backup tests passed too; that disk keeps no setgid mark, does not apply access lists and takes no name that is not text, so those tests were skipped there.

Tests: `tests/test_db_backup_linux.py`, 25 tests. They cover: that the working folder is held open as soon as it is made, half way and once the copy is written; an empty folder and one with a file in it, made after the working folder was removed, through a whole backup and in the clean-up alone; that no file and no folder is left open after a backup that is made, stopped by hand, failing, or refused for its folder; something else under the name of the working folder in the instant it is made; a setgid folder; the three access lists above and one that only lets another user read a folder; a link in the two instants; a folder whose name is not text, for the function and for the command (made, and refused the second time); the order in which the copy and the folder are handed to the disk, and a disk that refuses; a copy that the system itself does not let grow past a quarter of the database (a real refused write, in a program of its own); a file taken away in the instant it is looked at; and a second program that keeps putting a file or a folder under each of the nine names in the way of a backup at moments of its own, 150 backups against it, twice. In that test between five and seven backups in ten were made and the others given up; each one made is whole, each one given up leaves nothing, and the other program finds every file as it made it.

Results on 2026-11-29, final code:

- Linux, the four backup test files (291 tests): ordinary user, overlayfs: 291 passed. Ordinary user, tmpfs: 291 passed. Root, overlayfs: 285 passed, 6 skipped. Root, tmpfs: 285 passed, 6 skipped. On the folder shared from the Mac: 284 passed, 7 skipped.
- Linux, the racing test alone, 40 times as root on each file system and 25 times as an ordinary user on each, the five-commands-at-once tests with it for the ordinary user: no failure.
- Of the 25 new tests, 8 fail on Linux on the code as it was: the two with a folder made after the working folder was removed, the held-open test, the command with a name that is not text, the file taken away in the instant it is looked at, and three that call the new code in a way the old code does not have. On macOS 19 pass and 6 are skipped (access lists and names that are not text are things of Linux).
- macOS, every test of the project: 1164 passed, 6 skipped (the six Linux-only tests), in 126 seconds. Before the review it was 1145 tests.
- Linux, the look of stage 1 that the backup uses (`tests/test_db_integrity.py`), ordinary user, overlayfs: 115 passed, 4 skipped. The tests there that start the commands of the browser parts could not be run in the container.
- Since the same day every push and pull request is tested on GitHub, by `.github/workflows/tests.yml`: every test of the project, the browser tests among them, on a Linux machine of GitHub's (Ubuntu 26.04, kernel 7.0, glibc 2.43, the test folders on ext4, Python 3.12.16, SQLite 3.54.1, an ordinary user). First run: 1170 passed, none skipped, in 166 seconds. That is the first run of the whole project on Linux, and the first of the backup on ext4, with glibc and with a second version of SQLite. Two runs passed; the third failed in one test of the safety stop, which took for granted which of two requests that a page sends at once reaches the proxy first. That test now holds for either order; the program was not wrong.

Remaining limitations:

- Linux was a container on a Mac and, since the tests run on GitHub, a virtual machine of GitHub's with ext4. No Linux desktop or server of our own was used. Not tried: XFS and btrfs, network disks (NFS, SMB), USB sticks (FAT, exFAT, NTFS), disks reached through FUSE, an encrypted home folder, SELinux and AppArmor. On a disk that keeps no permissions or gives no second names the backup is refused by design; that was tried with stand-ins only, not on such a disk.
- Only SQLite 3.53.4 (container, musl) and 3.54.1 (GitHub, glibc) and Python 3.12 were used on Linux. Linux systems often carry an older SQLite; none was tried.
- The tests on GitHub run as an ordinary user on one system. They do not run as root or on macOS, and the by-hand checks above (a full disk, a file system that can only be read) are not part of them. A test that depends on the real clock can fail when it runs across midnight; that would show as a failed run with nothing wrong in the code.
- As root, permissions hold nobody back. The closed working folder (500) and the read-only backup (400) are no protection against a program running as root, and a database that belongs to another user is refused for root as for anyone else (tried by hand). SQLite still makes no working file as root; that test passes.
- Holding the working folder open closes the reuse of its number. It does not close the instants in which the system acts by name, listed in the two sections above: those are the same on Linux.
- On a Linux system that lets a user give a second name to a file of another user (`fs.protected_hardlinks = 0`; the usual setting is 1, as on the machine used), another user who can enter the folder of the backup could give the unfinished copy a name of their own. They could not read it, and the backup would be given up, because a copy with a second name is not accepted. Not tried: the setting could not be changed in the container.
- Access lists of other kinds (NFSv4 lists) and the lists of macOS are still not seen. The folders above the folder of a backup are still not checked.
- The other commands print paths too. Only `python -m canarychat.db` was changed to print a name that is not text. The runner, the reports and the other commands were looked at since and still fail there; see the next section.
- A message for a place that refuses a write names only the kind of error, which for a read-only file system is the bare word `OSError`.
- The racing test meets what it meets: it is random, and passing says that no fault showed in these runs. The other program in it only makes files where no file is; it does not take over a name the backup has, which the open points above are about.
- No power failure was tried, on Linux or anywhere.

Paths that the commands print, reviewed on 2026-11-29. Every module under `src/canarychat/` was read for the places where a command prints the path of a file or folder, and the commands that open no website were then run on Linux in a project folder whose name is not text. Nothing in the code was changed: this section says what was found. Tried with dummy records in test folders only.

How it was run: in the Linux container of the section above (kernel 6.8, Python 3.12.16, SQLite 3.53.4), as an ordinary user, with no network and the repository read-only. The project folder had a name with one byte that is no UTF-8 (`odd-` and the byte FF), and the output was set as on a desktop whose language is UTF-8: standard output then refuses what it cannot encode, and standard error spells it out. The container has no browser, proxy or site-list package, so empty stand-ins took their place; a command that opens a website or reads a traffic file could not be run there. The same commands were run on macOS before, in a folder with an accented letter and the output set to plain ASCII, with the same results.

Verified findings:

- Five modules print paths: `db.py`, `runner.py`, `reports.py`, `owners.py` and `canarytokens.py`. No other module prints anything: the capture, the classifier, the bait, message and receiver modules and the adapters have no output, and the output of the proxy is thrown away.
- Every path is printed in full, from the top folder on, so it holds the name of the home folder. A file that the owner names on the command line is printed as it was typed.
- `runner.py` prints, all to standard output: the traffic file of a run that an earlier command left unfinished, stored or not yet stored; the traffic file of a run stopped with Ctrl-C, in two messages; the path of the database inside a refusal, in three places; and the folder of the code when the project folder cannot be told. The errors of a run, the reasons that keep bait from being sent, the causes of the stop on all sending and the lists of hosts hold no path.
- `reports.py` prints the report file after the report (`Written to ...`), to standard output, and the path of the database inside a refusal, to standard error. The report itself holds no path.
- `owners.py` prints, to standard output: the file of the ownership list after a fetch; the path of the database inside a refusal; the folder of the code when the project folder cannot be told; and, when the list cannot be saved, the words of the system, which quote the file.
- `canarytokens.py` prints, to standard output: the setup file as the first line of `check` and of `store`; the setup file in the advice to make it private; the setup file after `init`, written or already there; the alert file that was named, in five refusals, twice in one of them; the setup file when it cannot be used for an alert; the path of the database inside a refusal, in two places; and the folder of the code when the project folder cannot be told.
- `db.py` prints: the database after it is made or brought up to date; for a backup the database, the backup file, and each `.partial` file and working folder left by a killed backup; for the check the file and its journal; and every refusal, to standard error, from about fifty messages that name a file or a folder. The note about a write that was cut off goes to standard error too, from every command that opens the database.
- What goes to standard error is always printed: a byte that is no text is spelled out (`\udcff`). So the refusals of `db.py` and of `reports.py` are safe. So is a path that is printed in quotes: the project folder named in `CANARYCHAT_PROJECT`, and the words of the system about a file.
- What goes to standard output is printed only if the output can encode it. `python -m canarychat.db` sets its output to spell such a byte out (since the section above). The other four commands do not, and each of them ends with a traceback and exit code 1 at the first path it prints.

Results on Linux, in the folder whose name is not text:

- `db`, `db --check`, `db --backup`: exit 0, the path printed with the byte spelled out.
- `canarytokens init`: the setup file was written; then a traceback, exit 1. A second `init`: traceback, exit 1.
- `canarytokens check` and `canarytokens store`: traceback at their first line, exit 1. Nothing is checked and nothing is stored, so in such a folder no link can be stored at all.
- `canarytokens alert FILE`, for a file that is not there: traceback, exit 1.
- `reports`: the report was written and printed; then a traceback at its last line, exit 1.
- `runner --recover` with no unfinished run: exit 0 (it prints no path). With a dummy run left unfinished, whose traffic file is not there: traceback, exit 1. With a database that others can read: traceback, exit 1.
- `reports` and `db --check` with a database that others can read: exit 1, with the refusal in one line on standard error and no traceback.
- `owners label` without an ownership list: exit 1, one line, no traceback (its message holds no path).
- `runner --recover`, `owners label`, `canarytokens check`, `reports` and `db` with the project folder named from the current folder on: exit 1, one line that quotes the name, no traceback.
- A request stored with the full path of its traffic file, which is what the runner writes for every request: SQLite refuses a text that is no UTF-8. Tried as one direct write of such a value to the dummy database, not in a run.

Tests: none was added, because nothing was changed. Every test of the project on macOS with this section in place: 1164 passed, 6 skipped (the six Linux-only tests of the backup), in 126 seconds. The commit before it, `e72aa3d`, passed on GitHub: 1170 passed, none skipped, in 162 seconds.

Remaining limitations:

- Nothing was fixed in this review. In a project folder whose name the output cannot encode, `canarytokens`, `reports`, `owners` and the runner ended with a traceback where they print a path, two of them after their work is done. This is fixed since: see the next section.
- On a Linux system set to UTF-8 this takes a folder name that is not UTF-8, which is rare. On any system it also happens when the output is set to an encoding that lacks a letter of the path, for example plain ASCII and a folder with an accent. macOS itself does not allow a name that is not text.
- Read and not run: `runner --send-bait`, `runner --plan`, the plain check of the runner, `owners fetch`, `owners record` and `owners withdraw`. They need websites, a setup that is ready, an ownership list or the network. The message after a Ctrl-C in a run was read only: it prints the traffic file, so the command would end with a traceback and exit code 1 in place of 130, with the run already on record.
- The runner stores the full path of the traffic file with every request (`raw_ref`). In a folder whose name is not text that write is refused, so a run there would fail to store its requests before any message matters. That was not tried in a run. The stored path also holds the name of the home folder, and it names another place once the project folder is moved.
- A traceback from an error that no command catches shows paths as well: of the code, and whatever the error names. These were not listed one by one. A database that cannot be brought up to date is one such case.
- The printed paths hold the name of the home folder. Output of a command that is pasted into a public text carries it. The report file does not.
- One name was tried (one byte that is no UTF-8) with one setting of the output on Linux, and one more on macOS. No test covered the four commands for this; only the backup command had one. The next section adds them.
- In the container the browser, proxy and site-list packages were stand-ins. What these commands do with the real packages on Linux is run on GitHub for every push, in a folder with an ordinary name.

One way for every command to print what its output cannot encode, added on 2026-11-29. It fixes what the review above found. Tried with dummy records in test folders only; no website was opened.

What was changed:

- `db.py` has a new function, `print_what_cannot_be_encoded()`. It holds the one line that the database command had at its start: standard output spells out what it cannot encode (`odd-\udcff`, `proj\xe9t`), as standard error always does.
- Each of the five commands calls it first, where the file is started as a program: `db.py`, `canarytokens.py`, `owners.py`, `reports.py` and `runner.py`. It is not called in `main()`, because the tests call `main()` with an output of their own.
- Nothing else was changed. No message was reworded and no path is printed in another form than before, where the output can encode it.

Verified, on macOS, in a project folder with an accented letter and the output set to plain ASCII (each command started as a program):

- `canarytokens init` writes the setup file, names it and ends with exit code 0. A second `init` says in one line that the file is there, exit code 1. Before, both ended with a traceback.
- `canarytokens check` and `store` print the setup file as their first line and then every entry with what it lacks. Before, they ended at that first line, so nothing was checked.
- `canarytokens alert FILE`, for a file that is not there, names the file in one line.
- `reports` writes the report, prints it, names its file and ends with exit code 0. Before, it ended with a traceback at its last line and exit code 1, with the report already written.
- `runner --recover`, with a dummy run left unfinished, names the traffic file in one line.
- `runner --recover`, `owners record`, `reports` and `db --check` refuse a database that others can read in one line that names it, and leave its permissions as they are.
- `db` and `db --check` print as before.
- A fault that the review had not found: `owners record` with an owner whose name the output cannot encode (`Société`, output in ASCII) stored the check and then said `Not recorded`, with exit code 1, and did not label the stored requests. The error of printing the name was taken for a refusal of the record. It now prints the name spelled out, labels the requests and ends with exit code 0.

Tests: new file `tests/test_command_output.py`, 26 tests. Each test of a command starts it as a program, once in a folder with an accented letter and the output set to ASCII, and once in a folder whose name is not text and the output set to UTF-8. One test reads the code and fails when a file that can be started as a program does not call the function first, so a command that is added later is held to it. Each of the five calls was taken out in turn, and each time the tests of that command failed. Every test of the project on macOS: 1179 passed, 17 skipped (the six Linux-only tests of the backup and eleven of the new ones), in 131 seconds. The commit with this change, `7db5ab2`, passed on GitHub, on Ubuntu: 1196 passed, none skipped, in 181 seconds. The eleven tests in a folder whose name is not text ran there for the first time.

Remaining limitations:

- The eleven tests in a folder whose name is not text can only run on Linux: on macOS such a folder cannot be made, and they are skipped. So a run of the tests on the Mac does not show them; the run on GitHub for each push does.
- Only what is printed was covered by this change. The runner stored the full path of the traffic file with every request, and SQLite refuses a text that is no UTF-8, so a run in a folder whose name is not text failed to store its requests. Fixed since: see the next section.
- `owners record` with an owner or a source that is not text was refused with the words of Python's own error (`'utf-8' codec can't encode ...`), exit code 1. Nothing is stored in that case. Fixed since: see the next section.
- A traceback from an error that no command catches still shows paths.
- `canarytokens.py` and `reports.py` read and write their text files in the encoding of the system, without naming one. Read only, not tried here. Fixed since: see the next section.
- Not run: `runner --send-bait`, `runner --plan` with a setup that is ready, the plain check of the runner, `owners fetch`, and the message after a Ctrl-C in a run. They need websites or the network. They print through the same output, so the change applies to them, but no test shows it.
- The printed paths still hold the name of the home folder.

Three faults of the same kind that the section above left open, fixed on 2026-11-29. Each is a place where text that is not UTF-8, or a system that is not set to UTF-8, broke something other than printing. Tried with dummy records in test folders only; no website was opened and nothing was fetched.

What was changed:

- The traffic file in a stored request (`capture.py`). Each request is stored with a pointer to its traffic file (`raw_ref`). The pointer held the full path of the file. It now names the file as the run's `traffic_file` does: from the project folder on (`data/traffic/run-7.flows#...`) when the file is inside that folder, by its full path otherwise. So the names of the folders above the project are no longer stored with every request: a folder name that is not text does not make the database refuse the request, the name of the home folder is not in the record, and the pointer still holds after the project folder is moved. DATA-MODEL.md says so in the `raw_ref` row.
- The owner commands (`owners.py`). `owners record` and `owners withdraw` refuse a host name, an owner, a source or a reason that is not text in UTF-8, in one line that says which of them it is (`Not recorded: the owner that was given is not text in UTF-8, so it cannot be stored; nothing was recorded`). Before, the line was the error of Python's encoder. An ownership list that holds such a name is refused as a list (`the ownership list holds a name that is not text`); before, it was taken, and the error came later, when a request was labelled with that name.
- The text files (`canarytokens.py`, `reports.py`). The setup file is written and read as UTF-8, which is what TOML is, and the report is written and read back as UTF-8, whatever encoding the system is set to.

Verified, on macOS:

- Before the change, on a system set to plain ASCII or to Latin-1, with a dummy tool whose name has an accented letter and a sign outside Latin-1: `reports` ended with a traceback and exit code 1, and left the report file of the day empty, because the file is emptied before it is written. A report of the same day that was there before is lost that way. With the change the report is written whole in UTF-8, printed, and the command ends with exit code 0.
- Before the change, on a system set to ASCII, a setup file with an accented letter in a reminder was refused whole (`it cannot be read as text`). With the change it is read, and `check` lists its entries with the reminder as it is in the file. Both were tried by hand on a system set to Latin-1 as well, with the same results after the change.
- `owners record` with the byte FF in the owner, in the source or in the host name, and `owners withdraw` with it in the reason: exit code 1, the one line above, and the owner check that was there before is the only one in the database.
- A request read from a traffic file inside the project folder names it from that folder on, and no part of the path above the project is in the pointer. The three ways of reading a traffic file give the same pointer for the same request; the runner matches one against the other when it records bait of another test. A file outside the project folder is named by its full path.
- A request is stored in a project folder with an accented letter in its name, and its pointer leads back to the file.

Tests: 16 new ones, in `tests/test_capture.py` (4), `tests/test_owners.py` (6) and `tests/test_command_output.py` (6). Two older tests of the capture were brought in line with the new pointer. Seven of the changed places were taken out in turn, and each time tests failed. The two in `canarytokens init` cannot fail a test: the empty setup file holds plain ASCII only. Every test of the project on macOS: 1194 passed, 18 skipped (the six Linux-only tests of the backup, the eleven of the section above and one new one), in 136 seconds. The commit with this change, `8f86a0a`, passed on GitHub, on Ubuntu: 1212 passed, none skipped, in 212 seconds.

Remaining limitations:

- A request stored in a project folder whose name is not text: the test for it can only run on Linux, so a run of the tests on the Mac skips it; the run on GitHub for each push does not. On macOS the same test runs with an accented letter in the name.
- A whole run in such a folder was not tried: the proxy and the browser are started with paths in that folder, and whether they take them is not known. Only the storing of requests from a traffic file that is already there is covered.
- A traffic file outside the project folder is still stored by its full path, in `raw_ref` and in `traffic_file`. If that path is not text, the database refuses it as before. The commands always save traffic inside the project folder; only code that names another folder gets there.
- Records written before this change keep the full path. They are not rewritten: records are never changed. Nothing in the code reads the path part of an older pointer.
- The encoding of the system was tried as plain ASCII in the tests, and as Latin-1 by hand, on macOS. The tests use settings that every system has; on a system where they do not give ASCII the two tests are skipped.
- Not covered: the name or the operator of a tool that is not text. The commands write tool records with names from the code only.
- A traceback from an error that no command catches still shows paths, and the paths that the commands print still hold the name of the home folder.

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
10. Encryption of the bait database and its backups (PRD decision 8).

Check: 7 days of runs with no manual work; every event matched to one tool and message; control bait silent; the self-test alarm arrives every day; the bait database and its backups are encrypted.
Needs from the owner: a decision on where tests are sent from (laptop or rented server), a decision on how the bait database is encrypted, and a free Cloudflare account.

State on 2026-11-29. Some of this was built before release 1 passed its check, because it could be tried with made-up local data.

| Task | State |
| --- | --- |
| 1. Database | Built. Version 2 added the owner checks, version 3 the safety stop and version 4 the record of how a run ended and how much of its traffic is stored; an older database is brought up to date when it is opened. An update that fails leaves the file as it was and usable. Every command opens the one database of the project folder, in whatever folder it is started |
| 2. Bait maker | Partly: bait can be stored, the seven hand-made links of release 1 can be checked and stored from a private file, and each website's own link is put into a hand-written message; nothing makes the values yet, and no AI model writes the messages |
| 3. Web adapter | Partly: the adapter and 5 of 20 sites. It can send a message with bait, which the runner saves; it checks the page before the bait is given to it, and types only into a box that belongs to a page of the tested website. No bait has been sent to a real site |
| 4. Traffic capture | Built for website runs: every request is saved, searched for the bait and for all other stored bait, labelled first party or third party against the website being tested, and given an owner where one can be verified. The owner comes from an exact match of the host's registered name in the DuckDuckGo Tracker Radar entity list, or from the tool record for the tool's own site; in every other case it stays unknown. The report counts traffic as verified only when the owner is known and is not the tool's own, and only for a tool whose own operator is verified: a check that stands names the owner of the tool's own site. For a site the list does not know, a person can record the owner together with where it was verified, correct that record with a new one, or take it back. Every stored owner points to the record of how it was verified (the copy of the list, the tool record, or the person's source); the database refuses an owner without one, and a name without one, or one that was taken back, is shown as unknown and never counts. Open: a way for a person to overrule an entry of the list that is wrong; who made a manual check is not stored, because the project has one owner; a person still confirms the owner before any claim |
| 5. Receivers and matcher | Partly: an alert in hand is recorded and traced to its tool, the saved alert email of the Canarytokens self-test is read, checked and recorded, the saved alert email for the control link is recorded as a control alarm that ends all sending of bait, and the saved alert email for a website link is recorded as an access to that bait, with no class; no real receiver is connected |
| 6. Classifier | Partly: control alarm, self-test and the control checks; the other six classes and the result levels are missing |
| 7. Daily runs | Partly: the daily limit, the recording of failed, blocked and interrupted runs, and the closing of runs that a killed program left unfinished; no schedule, retry or breakage report |
| 8. Alarm notification | Not started |
| 9. Private report | Built in a basic form. It also lists, for each tool, the owners of the sites its test runs contacted, with "owner unknown" where none is verified, and the owners that a person recorded with their sources |
| 10. Encryption | Not started. Waiting for the owner: PRD decision 8. Until then the database and its backups are private files, which only the owner can read, and are not encrypted |

Added on 2026-11-30: task 10. PRD.md section 10 says the bait database is encrypted, and decision 8 was listed as needed before release 2, but no task of this release built it. It is the first task of stage 4 in the order of work above.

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
Needs from the owner: a separate Telegram account for the project, on a second phone number that belongs to the owner, and PRD decision 9.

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
