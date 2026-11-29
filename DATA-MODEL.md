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
| result, error | sent (an answer came back), failed or blocked, with the error. The error names the step and the kind of error only, never the message text (rule 4). A sent run has an error only when its traffic could not be saved |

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
| raw_ref | Pointer to the full saved request: the traffic file of the run, then `#`, then the ID of the request inside it |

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

- One SQLite file, by default `data/canarychat.sqlite`, readable by its owner only. `uv run python -m canarychat.db` creates it.
- A database made by an older version of the code is brought up to date when it is opened. Each step only adds tables, fields and rules, and happens completely or not at all; a step that fails leaves the file as it was. The current version is 2: it added owner_check and the link to it.
- Times are text such as `2026-12-03T09:15:02.123Z`: always UTC, always milliseconds, so sorting the text sorts by time. Dates are text such as `2026-12-03`.
- Yes and no fields (bait_seen, control_ok) hold 1 or 0.
- The database itself refuses: a link to a record that does not exist; a value outside the lists in section 2; a time in another format; a second message for the same bait; a message that carries control or self-test bait; the same bait value twice; deleting any record; an owner on a request without the check that verified it; and changing a check of an owner.
- Not refused: a check written by hand that replaces itself. No code writes one, and reports read it as owner unknown.

Not decided: how rule 1 applies to fields that are filled in later. Today the database blocks deleting but not changing.
Some fields are empty when the record is written (run.finished_at, message.answer, bait.retired_at, canary_event.class, disclosure.reply), and tool.status and finding.state change over time.
Rule 9 hashes each day's records, so a later change to an old record would also change that day's hash.
The choices are: allow an empty field to be filled once, or store every later fact as a new record. Corrections also need a field that points to the old record; only owner_check has one so far.
The owner checks already work the second way: a check cannot be changed, and a correction is a new check that points to the old one. The owner fields of capture_flow are filled once and then left alone.

Not covered yet: a "Shares prompts" finding rests on capture_flow records, but an incident links only to canary events.

## 5. Sizes to expect

At 50 tools and up to 10 messages each per day: at most 500 messages a day, with 3 or 4 bait values each.
Saved traffic is the large part. The UC Davis study needed about 700 MB per extension for a full session, so traffic is kept only for the minutes around each message.
