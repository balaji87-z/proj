# Data model

Last updated 2026-11-29. This lists what is stored and how the records link. Field names are proposals.

## 1. How records link

```
tool 1---* run 1---* message 1---1 bait 1---* bait_value 1---* canary_event
            |                                                    |
            *                                                    *
       capture_flow                                          incident *---1 finding 1---* disclosure
```

One message carries one bait. One bait is a set of several values (a link, a fake login, a fake AWS key, and a DNS name where possible).
One value can have many events. Events are grouped into an incident. Incidents support a finding about a tool.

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
| group | target, comparison or control |
| status | candidate, active, not_testable or dropped, with a reason |
| added_at | Date |

### run

| Field | Meaning |
| --- | --- |
| id, tool_id | Which tool |
| started_at, finished_at | Times in UTC |
| adapter, adapter_version | What sent the message |
| sender_ip | The address the test came from |
| result | sent, failed or blocked, with the error |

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
| value | The secret itself |
| receiver | Which receiver waits for it |

### message

| Field | Meaning |
| --- | --- |
| id, run_id, bait_id | Links |
| template | The text the AI model wrote, with placeholders |
| text_sent | The final text with bait |
| answer | What the tool replied |
| sent_at | Time in UTC |

### capture_flow

One row per network request seen during a run.

| Field | Meaning |
| --- | --- |
| id, run_id | Links |
| time, method, host, path | The request |
| host_owner, party | Owner of the domain; first or third party |
| bait_seen | Whether the bait appears in the request, and in which encoding |
| raw_ref | Pointer to the full saved request |

### canary_event

One row per access to a bait value.

| Field | Meaning |
| --- | --- |
| id, bait_value_id | Links |
| time | When it happened, and when we learned of it |
| kind | link_open, dns_lookup, login_try or aws_call |
| source_ip, network, country | Where it came from |
| client | Browser or program name as reported |
| detail | For example the AWS action tried, or the user name typed |
| class | platform_fetch, expected_fetch, unclear, delayed_access, credential_use, after_disclosure, control_alarm or self_test (defined in EVIDENCE-RULES.md section 2) |

### incident

| Field | Meaning |
| --- | --- |
| id, tool_id | Links |
| events | The events it groups |
| level | Result level from EVIDENCE-RULES.md |
| summary | Plain-language summary |
| control_ok | Whether control bait was silent at the time |

### finding

| Field | Meaning |
| --- | --- |
| id, tool_id, level | What is claimed about the tool |
| incidents | The incidents that support it |
| first_seen, last_seen | Dates |
| tests_total | How many tests the claim rests on |
| state | draft, disclosed, published, fixed or withdrawn |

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

## 4. Sizes to expect

At 50 tools and up to 10 messages each per day: at most 500 messages a day, with 3 or 4 bait values each.
Saved traffic is the large part. The UC Davis study needed about 700 MB per extension for a full session, so traffic is kept only for the minutes around each message.
