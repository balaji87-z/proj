# Evidence rules

Last updated 2026-11-29. These rules decide what the project may claim about a tool.
The aim is that no honest tool is ever blamed. When in doubt, the lower level is used.

## 1. The two kinds of evidence

| Kind | What it shows | When it is available |
| --- | --- | --- |
| Traffic evidence | Which servers the tool's page or extension sends the message to from our test browser, at the moment it is sent | At once, for websites and extensions |
| Canary evidence | That someone later read or used the message | Hours to weeks later, for every kind of tool |

Traffic evidence stops at the tool's own server. If that server passes the message on to a model provider or anyone else, the traffic does not show it. Only canary evidence reaches behind the tool's server.

## 2. Classes of canary event

Every access to bait gets exactly one class.

| Class | Definition | Counts as a leak? |
| --- | --- | --- |
| Platform fetch | The platform that carries the message opens a link by itself, for example a messaging app building a link preview | No |
| Expected fetch | The tool or its model provider opens the link within 10 minutes of the message, with an automated client, to answer the question | No |
| Unclear | A link is opened between 10 minutes and 24 hours after the message, or within 10 minutes by something other than an automated client | No (kept, does not count alone) |
| Delayed access | A link is opened more than 24 hours after the message | Yes, weak |
| Credential use | A fake password is tried, or a fake AWS key is used, at any time | Yes, strong |
| After disclosure | Any event after part of the bait was shared with the tool maker | No (kept, but not counted) |
| Control alarm | Any access to control bait, which was sent to nobody | Not a leak by a tool; it means our own store leaked, and all publishing stops |
| Self-test | Our own daily access to self-test bait | No; it proves the receivers work |

The network an access comes from, and whether it was a normal browser, are recorded as detail. They do not change the class.
Control alarm and self-test are given the moment the event is recorded, because they follow from the purpose of the bait alone.
Self-test bait is made fresh each day and opened by us straight away. An access more than 45 minutes after the bait was made is not ours: it gets no class and is left for a person to judge.
No honest use exists for a password or key that was only ever typed into a chat. That is why credential use is strong evidence at any time.

## 3. Result levels

| Level | Claim | Minimum evidence |
| --- | --- | --- |
| Leak proven | "Bait that only this tool received was used by someone." | One credential use, with every check in section 4 passed |
| Prompts retained | "Messages sent to this tool were kept, and links in them were opened later." | Delayed access on two different baits, on different days |
| Shares prompts | "This tool's page (or extension) sends your message straight to another company." | The bait text is seen in traffic from our test browser to a domain the tool's operator does not own, in two separate runs |
| No alarm so far | "We tested N times from DATE to the board date and saw nothing." | At least 30 days of tests up to the board date, and none of the above applies |
| Result pending | "No result can be shown yet." | Fewer than 30 days of tests up to the board date, or the exception below |
| Not testable | "We could not test this tool." | Login, CAPTCHA, payment or a bot block stopped the test |

The board date is 7 days plus one waiting period before today. The 7 days are for checking an event and sending the report to the maker. The board shows test results only up to the board date.

- "No alarm so far" always states both dates: "N tests from DATE to BOARD DATE, no alarm."
- A finding made after the board date changes nothing on the board. When the board date reaches the day of the finding, the waiting period is over and the finding is published.
- So the board gives no hint about a finding while the maker has time to answer.
- The exception: if a finding is still unpublished when the board date reaches its first event (the checks took longer than 7 days, or the maker was given more time), the tool shows "Result pending" until the finding is published. In that case the board does hint that something was found, so this is kept rare.

"Prompts retained" does not claim that a person read the message. Model providers' own crawlers also open links days later (RESEARCH.md section 3). The claim is only that the message was kept and that something opened the link.

"Shares prompts" covers only what leaves our test browser: analytics, advertising, session recording, or a model provider that the page calls directly. A wrapper tool that passes the message on from its own server gets no "Shares prompts" result for that, because it cannot be seen.
The owner of a domain is taken from the ownership list (DuckDuckGo Tracker Radar), from the tool record, or from a check that a person recorded together with the source that verified it. A person confirms the owner before the claim. A domain whose owner is unknown, has no record of how it was verified, was taken back, or is the tool's own operator, supports no "Shares prompts" result.
The tool's own operator must be known and verified in the same way before any domain counts for that tool: a check that stands names the owner of the tool's own site. Without it, a domain with a verified owner could still be the tool's own, so no traffic supports a "Shares prompts" result for that tool.
"Shares prompts" is not always wrong-doing. The claim is only that the user's message reaches that other company, and whether the tool tells its users so.

## 4. Checks before any "leak" claim

All must be true:

1. The bait was sent to exactly one tool, exactly once. The database shows this.
2. Control bait (sent to nobody) has never fired.
3. For Telegram: bait sent to our own control bot has not fired.
4. The bait does not appear anywhere outside our protected store: not in logs, screenshots, error reports, or unencrypted or cloud backups.
5. The message-writing AI model was never given the bait.
6. The event came before any disclosure that contained the bait.
7. The raw record of the event exists and its time is consistent with the message time.
8. A second person, or a second read on a later day, agrees with the class given to the event.

If any check fails, the event is recorded but supports no claim.

The experiment report makes checks 1, 2, 3, 6 and 7 from the database and calls an event that passes them "verified evidence". Checks 4, 5 and 8 need a person, so "verified evidence" is not yet a claim. For traffic, "verified" means the two separate runs in section 3 were seen and the host is known to belong to another company.

## 5. Finding where in the chain the leak is

A canary shows that a message leaked. It does not show where. A message can pass through the tool, a router, a model provider and their logging services.

- The claim names the tool we sent the message to, because that is what the user chose.
- The wording is "bait sent only to X was used", never "X stole it" and never "X was hacked".
- If traffic or tracing shows a hidden company in the chain, it is reported as an observation.

## 6. What is not evidence

- A privacy policy that sounds bad.
- A server in a certain country.
- A slow or strange answer from the tool.
- An antivirus or scanner verdict about an extension.
- The tool blocking our robot.
- A link opened once during the answer.

## 7. Wording

| Level | Allowed wording | Not allowed |
| --- | --- | --- |
| Leak proven | "A password sent only to X on 3 Dec was tried on 5 Dec from a network in Y." | "X steals passwords" |
| Prompts retained | "Links sent only to X were opened 3 and 9 days later." | "X spies on users", "X's staff read your chats" |
| Shares prompts | "X's page sends the full message to Z." | "X sells your data" |
| No alarm so far | "120 tests from 1 Dec to 31 Jan, no alarm." | "X is safe" |
| Result pending | "Result pending." | Any hint about what was found |
| Not testable | "We could not test X: it asks for a login." | "X hides from testing" |

## 8. Changing a result

- A finding is withdrawn at once if a check in section 4 is later found to have failed. The withdrawal stays visible.
- A fixed problem is marked "fixed" with the date; the history stays.
- The numbers in this file (10 minutes, 45 minutes, 24 hours, two baits, 30 days, 7 days) are starting values. They are reviewed after the first 30 days of data.
