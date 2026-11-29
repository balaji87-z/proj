# Threat model

Last updated 2026-11-29. This is about threats to the project itself: what could make its results wrong, or harm its owner.

## 1. What must be protected

| Asset | Why it matters |
| --- | --- |
| Bait database | If it leaks, bait fires without any tool leaking, and honest tools get blamed |
| Evidence records | They are the only support for every public claim |
| Canary receivers | If they go down, leaks are missed |
| The owner's identity, home address and accounts | Some of the people who use stolen bait are criminals |
| The project's reputation | One wrong accusation ends its usefulness |

## 2. Threats and answers

| # | Threat | What happens | Answer |
| --- | --- | --- | --- |
| 1 | Our own bait store leaks (malware, cloud sync, backup, shared screenshot) | False "leak" results | Database on one machine, encrypted, outside synced folders; control bait that must stay silent; bait never written to logs |
| 2 | The message-writing AI model sees bait | The model's provider becomes a second holder of the bait | Local model; bait inserted after the text is written |
| 3 | Something in the test browser copies the message (sync, another extension, crash reporter, spell-check service) | False blame on the tool | Fresh browser profile per run, no sign-in, no sync, one extension at most, online spell-check off |
| 4 | The platform fetches links itself (messaging link previews, safe-browsing checks) | A fetch that looks like a leak | Previews switched off; "platform fetch" class; credential bait does not have this problem |
| 5 | Attackers recognise the bait as fake and do not use it. This is known to work for free Canarytokens AWS keys: a free scanner identifies them without using them | Leaks are missed | Several kinds of bait per message; the fake login cannot be checked without trying it; own AWS keys and domains later; never claim "safe" |
| 6 | Tools detect the robot and behave well, or block it | Leaks are missed | Low volume, varied realistic messages, real browser |
| 7 | Someone triggers bait on purpose to frame a tool or confuse results (for example after a disclosure) | Wrong or noisy results | Disclosures share only part of a bait value; bait is retired when shared; later events are not counted |
| 8 | Evidence is questioned or altered | Claims cannot be defended | Records are never edited; raw data kept; hashes of daily records stored separately |
| 9 | A malicious extension or app attacks the test machine | Compromise of the machine and the bait store | Tests run in an isolated browser, later in a virtual machine; no personal data on the test machine |
| 10 | Text returned by a tool tries to instruct our AI model (prompt injection) | Wrong summaries, or leaked data | The summary model reads only structured event data, has no tools and no network |
| 11 | Canary receivers are attacked or flooded | Missed or fake events | Hosted or static receivers with no data behind them; rate limits; events without a valid bait ID are ignored |
| 12 | The owner is identified through test traffic or domain records | Harassment, legal threats, attacks | Tests sent from a rented server or VPN; a separate Telegram account (on a second number that belongs to the owner) and a separate email for the project; private domain registration |
| 13 | A named tool answers with legal threats | Cost and stress | Evidence-only wording; maker told first; legal check before the first publication (see ETHICS-AND-LEGAL.md) |
| 14 | A dependency or tool we install is malicious | Compromise of the test machine | Few, well-known dependencies; pinned versions |
| 15 | The project is used as a guide for harm | Others copy the method to attack | The method is already public (Dragos, IMDEA); the project publishes no stolen data and no attack tools |

## 3. What is accepted

- A leak that never uses the bait will not be seen. This is stated on every result.
- A tool that treats robots differently from people can pass the test.
- Hosted bait (Canarytokens) depends on a third party staying online.
- A careful thief can recognise a free Canarytokens AWS key and leave it alone. A silent AWS key means little.
- Traffic capture cannot see what a tool's own server passes on to other companies. Only canaries cover that.

## 4. Checks that run all the time

1. Control bait: created daily, sent to nobody. Any event on it stops all publishing. The cause must be found, and results that rest on bait made before the alarm are no longer trusted (PRD B4).
2. Own control bot on Telegram: receives bait like any other bot. Any event on that bait fails the control check too, except a fetch by Telegram itself.
3. Receiver self-test: once a day we open self-test bait ourselves, and the alarm must appear in the database. Control bait is never used for this. Every value of the bait must show an alarm within 45 minutes of the bait being made (AWS key alerts can take 30). After that the self-test has failed, and real alarms may be getting lost as well.
4. Adapter health: a run that fails three days in a row is flagged.

## 5. Open points

1. Whether to send tests from the laptop or from a rented server or VPN (threat 12; PRD decision 7).
2. How the database is encrypted (threat 1; PRD decision 8).
3. When to move from free Canarytokens AWS keys to our own keys (threat 5; RESEARCH.md section 3). It needs an AWS account and the check of AWS rules in ETHICS-AND-LEGAL.md section 4.
