# Data model

Last updated 2026-11-29. This lists what is stored and how the records link.
The tables are created by `src/canarychat/db.py`. A test compares every field named in section 2 with the real tables, so this file and the code cannot drift apart.

## 1. How records link

```
tool 1---* run 1---* message 1---1 bait 1---* bait_value 1---* canary_event
            1                                                    *
            |                                                    |
            *                                                    1
       capture_flow                                          incident *---1 finding 1---* disclosure
            *
            |
            1
       owner_check
```

Read `1---*` as "one to many": one tool has many runs, and many events belong to one incident.

One message carries one bait. One bait is a set of several values (a link, a fake login, a fake AWS key, and a DNS name where possible).
One value can have many events. Events are grouped into an incident. Incidents support a finding about a tool.
Control bait and self-test bait have no message, because they are sent to nobody.
A request whose host has a known owner points to the owner_check that verified it. One check serves many requests.
A safety_stop record points to what caused it: the canary event on the control bait, or the run, the bait and the request in which bait of another test was found.

## 2. Records

### tool

| Field | Meaning |
| --- | --- |
| id | Internal ID |
| name, type | Name; type is website, telegram_bot, extension or android_app |
| address | URL, bot name, store ID or package name |
| operator | Who runs it, if known |
| users, users_source | User count and where the number came from |
| needs_login | Yes, no or unknown |
| tool_group | target, comparison or control |
| status, status_reason | candidate, active, not_testable or dropped, with a reason |
| added_at | Date |

### run

| Field | Meaning |
| --- | --- |
| id, tool_id | Which tool |
| started_at, finished_at | Times in UTC |
| adapter, adapter_version | What sent the message |
| sender_ip | The address the test came from |
| result, error | sent (an answer came back), failed or blocked, with the error. Empty for a run that was stopped by hand or that the program never finished: what the tool would have done is not known. The error names the step and the kind of error only, never the message text (rule 4). Several things that went wrong are joined with `; `. A sent run has an error only when something is wrong with its traffic: it could not be saved, the capture proxy stopped early, its file could not be read to its end, or it held bait of another test (then a safety_stop record says which) |
| traffic_file | The file the capture proxy saves the traffic of the run in. Written before the browser opens, so that a run the program never finished can still be given its requests. Written once and never changed; the file itself is only ever read. A file inside the project folder is named from that folder on (`data/traffic/run-7.flows`), so the record names the same file in whatever folder a later command is started; a file outside it is named by its full path. Empty for a run without traffic capture |
| interrupted | Empty for a run that came to its end. by_hand: a person or a signal stopped the program during the run. browser_crash: the browser or its page died during the run (the result is then failed). program_ended: a later command found the run without an end on record, because the program was killed or the computer went down; finished_at is then the time it was found. Written once |
| traffic | How much of the run's traffic is stored as capture_flow records. complete: every request of a run that came to its end, with the proxy running until then and its file read to the end. partial: what could be saved of a run that was interrupted, whose proxy stopped early, whose file is cut off, or whose traffic was stored by a later command; there may have been more requests. Empty: nothing is stored yet (if traffic_file is filled, the next command stores it), or the run is from before this was recorded. Written once: partial never becomes complete |

### bait

One set of fake secrets, made for one message.

| Field | Meaning |
| --- | --- |
| id | Internal ID (the "bait ID") |
| purpose | tool (sent to one tool), control (sent to nobody) or self_test (opened by us to prove the receivers work) |
| created_at | Time |
| retired_at | Set when part of the bait is shared in a disclosure; later events are marked |

### bait_value

One fake secret inside a bait.

| Field | Meaning |
| --- | --- |
| id, bait_id | Links |
| kind | link, login, aws_key or dns |
| value | The secret itself. No two records hold the same value |
| receiver | Which receiver waits for it |

### message

| Field | Meaning |
| --- | --- |
| id, run_id, bait_id | Links. A bait can be in one message only, and only if its purpose is tool |
| template | The message before the bait was put in, with placeholders. Written by hand for release 1, by the AI model later |
| text_sent | The final text with bait |
| answer | What the tool replied |
| sent_at | Time in UTC |

### capture_flow

One row per network request seen during a run.

| Field | Meaning |
| --- | --- |
| id, run_id | Links |
| time, method, host, path | The request |
| party | first or third, set when the request is stored. first: the host is on the same site as the tested website (the tool's address), where a site is the registered name from the Public Suffix List, so `www.example.com` and `api.example.com` are one site. third: any other site. Empty when the tool is not a website |
| host_owner | The company that owns the host, as written when the request was labelled. Empty means unknown: the owner could not be verified. Filled after capture, and only where it is empty. The party label compares names only: a tool's own second domain is also labelled third, so "Shares prompts" needs an owner that is known and is not the tool's own, and a verified owner of the tool's own site to compare it with |
| owner_check_id | The owner_check that verified host_owner. The database refuses an owner without one. Reports read the owner through this link, so a check that was corrected or taken back changes what they show |
| bait_seen, bait_encoding | Whether the bait appears in the request, and in which encoding: plain, url, json or base64. Empty when the request was not searched |
| raw_ref | Pointer to the full saved request: the traffic file of the run, then `#`, then the ID of the request inside it. The file is named as in the run's traffic_file: from the project folder on (`data/traffic/run-7.flows#...`) when it is inside that folder, by its full path otherwise. Records written before 2026-11-29 hold the full path in every case |

### owner_check

One row per check of who owns a site. A site is the registered name of a host, such as `example.com` for `api.example.com`.

| Field | Meaning |
| --- | --- |
| id | Internal ID |
| site | The registered name the check is about |
| owner | The company that owns the site. Empty only in a check that takes an earlier one back: the owner is unknown again |
| method | list: the site is listed under exactly one company in the ownership list (DuckDuckGo Tracker Radar). tool_record: the site is the tool's own and the tool record names its operator. manual: a person looked it up, for a site the list does not know |
| source | Where the owner was verified. list: the list and the SHA-256 of the copy that was used. tool_record: which tool record. manual: what the person read, such as the address of the site's legal notice; for a check that takes one back, the reason |
| checked_at | Time in UTC when the check was recorded |
| replaces_id | The earlier manual check of the same site that this one corrects or takes back. A check is replaced at most once |

### safety_stop

One row per cause of the safety stop. While this table holds a row, no bait is sent from the database again: not by a later command, and not after the program is started again. Nothing takes a row away.

| Field | Meaning |
| --- | --- |
| id | Internal ID |
| reason | control_alarm: control bait, which is sent to nobody, was accessed. isolation_fault: the traffic of a run held bait that was not the bait of that run |
| recorded_at | Time in UTC when the cause was recorded |
| bait_id | The bait that was where it must not be: the control bait, or the other test's bait that was found. Empty only for an isolation fault from before this table existed, when the bait was not stored |
| canary_event_id | control_alarm: the access to the control bait. It holds the time, the address it came from and the raw alert |
| run_id | isolation_fault: the run whose traffic held the bait |
| capture_flow_id, requests | isolation_fault: the first stored request of that run that held the bait, and how many requests held it |
| detail | The same in words, with the hosts the requests went to and the form the bait was found in. Never a bait value |

### canary_event

One row per access to a bait value.

| Field | Meaning |
| --- | --- |
| id, bait_value_id | Links |
| occurred_at, learned_at | When it happened, and when we learned of it |
| kind | link_open, dns_lookup, login_try or aws_call |
| source_ip, network, country | Where it came from |
| client | Browser or program name as reported |
| detail | For example the AWS action tried, or the user name typed |
| class | platform_fetch, expected_fetch, unclear, delayed_access, credential_use, after_disclosure, control_alarm or self_test (defined in EVIDENCE-RULES.md section 2). Empty until the event has been classified |
| raw | The alert exactly as the receiver sent it (rule 2) |

### incident

| Field | Meaning |
| --- | --- |
| id, tool_id | Links |
| level | Result level from EVIDENCE-RULES.md section 3: leak_proven, prompts_retained, shares_prompts, no_alarm_so_far, result_pending or not_testable |
| summary | Plain-language summary |
| control_ok | Whether control bait was silent at the time |

### incident_event

The events an incident groups. One event belongs to at most one incident.

| Field | Meaning |
| --- | --- |
| canary_event_id, incident_id | Links |

### finding

| Field | Meaning |
| --- | --- |
| id, tool_id, level | What is claimed about the tool |
| first_seen, last_seen | Dates |
| tests_total | How many tests the claim rests on |
| state | draft, disclosed, published, fixed or withdrawn |

### finding_incident

The incidents that support a finding. One incident supports at most one finding.

| Field | Meaning |
| --- | --- |
| incident_id, finding_id | Links |

### disclosure

| Field | Meaning |
| --- | --- |
| id, finding_id | Links |
| sent_to, sent_at | Who was told and when |
| shared | What was shared (only part of each bait value) |
| reply | Their answer |
| publish_after | Earliest date the finding may be published |

## 3. Rules

1. Records are never edited after they are written. A correction is a new record that points to the old one.
2. Every event keeps the raw data it was built from.
3. All times are stored in UTC.
4. Bait values exist only inside the protected store: the bait_value records, the message record and the saved traffic of that run. They never appear in logs, screenshots or error reports.
5. A bait is used for one message only. If the send fails, the bait still counts as used and is never sent again.
6. Public outputs read only: findings that were published (including ones later fixed or withdrawn), and test counts up to the board date (7 days plus one waiting period before today; EVIDENCE-RULES.md section 3).
7. A finding in state draft or disclosed changes nothing in public outputs. If its first event is on or before the board date, the tool is shown as "Result pending", never as "No alarm so far".
8. Attacker IP addresses are stored in full as evidence and shown partly masked in public.
9. A hash of each day's records is stored in a separate place, so later changes can be detected.

## 4. How the database stores and checks this

- One SQLite file, `data/canarychat.sqlite` in the project folder, readable by its owner only. `uv run python -m canarychat.db` creates it. Every command opens this one file, in whatever folder it is started: the project folder is found from the place of the code, and no command makes a database anywhere else. A file that already exists is used only if no other user can read or write it; no command opens one that is not private, and none makes it private itself.
- A file that already exists is looked at before it is used, read-only: SQLite's integrity check, every link between records, the schema version, and whether the tables, fields, indexes and triggers are the ones the code makes for that version. A damaged file, a file of a version the code does not know and a file that is not a database of this code are refused by every command and left exactly as they were found: not repaired, not written over, not removed, not replaced, not brought up to date. A database is made only in a file that the command created in that moment, so nothing that is already there becomes a new, empty database. `uv run python -m canarychat.db --check` does the look alone and says what it found.
- `uv run python -m canarychat.db --backup` writes a backup to a new file in `data/backups/`, or to a file it is given. The database is only read. The copy is made by SQLite's backup API from one moment of the database, and it gets the name of a backup only after it passed the same look and holds exactly the records of the database; until then it is called `.partial`. SQLite writes the copy to its file while it reads the database, so a large database is not held in memory; for that it is given the copy under a second name in a private folder beside it (`.partial.work`), which is gone before the copy is checked. Nothing that is already there is written over, and all a backup ever removes is its own unfinished copy and that folder. A backup is readable by its owner only and cannot be written to. No command restores one yet.
- A database made by an older version of the code is brought up to date when it is opened. Each step only adds tables, fields, rules and the records that follow from older ones, and happens completely or not at all; a step that fails leaves the file as it was. Version 2 added owner_check and the link to it. Version 3 added safety_stop, and it writes a safety_stop record for every access to control bait and every run with other bait in its traffic that the older database already held. The current version is 4: it added traffic_file, interrupted and traffic to run. Runs from before stay empty in all three, because what they would say was not recorded then.
- Times are text such as `2026-12-03T09:15:02.123Z`: always UTC, always milliseconds, so sorting the text sorts by time. Dates are text such as `2026-12-03`.
- Yes and no fields (bait_seen, control_ok) hold 1 or 0.
- The database itself refuses: a link to a record that does not exist; a value outside the lists in section 2; a time in another format; a second message for the same bait; a message that carries control or self-test bait; the same bait value twice; deleting any record; an owner on a request without the check that verified it; changing a check of an owner; changing or deleting a safety stop; any new message with bait while a safety stop is on record; traffic marked complete for a run that was interrupted or has no result; and changing a run's traffic file, how it was interrupted, or how much of its traffic is stored, once that is written.
- The database itself writes the safety_stop record when an access to control bait is stored, in the same step, whoever stores it. The runner writes the record for bait of another test in the traffic of a run.
- Not refused: a check written by hand that replaces itself. No code writes one, and reports read it as owner unknown.

Not decided: how rule 1 applies to fields that are filled in later. Today the database blocks deleting but not changing.
Some fields are empty when the record is written (run.finished_at, message.answer, bait.retired_at, canary_event.class, disclosure.reply), and tool.status and finding.state change over time.
Rule 9 hashes each day's records, so a later change to an old record would also change that day's hash.
The choices are: allow an empty field to be filled once, or store every later fact as a new record. Corrections also need a field that points to the old record; only owner_check has one so far.
The owner checks already work the second way: a check cannot be changed, and a correction is a new check that points to the old one. The owner fields of capture_flow are filled once and then left alone. The fields of a run that say how it ended and how much of its traffic is stored (traffic_file, interrupted, traffic) are filled once too, and there the database itself refuses a later change.

Not covered yet: a "Shares prompts" finding rests on capture_flow records, but an incident links only to canary events.

## 5. Sizes to expect

At 50 tools and up to 10 messages each per day: at most 500 messages a day, with 3 or 4 bait values each.
Saved traffic is the large part. The UC Davis study needed about 700 MB per extension for a full session, so traffic is kept only for the minutes around each message.
