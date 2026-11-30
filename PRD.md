# CanaryChat: product requirements (PRD)

Status: draft 3, 2026-11-29. Owner: Kavin Harish. "CanaryChat" is a working name.
This document says what the product must do, not how the code is written. What is built so far is listed in README.md and ROADMAP.md.

## 1. Summary

CanaryChat is a system that finds out which third-party AI tools leak what users type into them.
It sends each tool a message that contains a fake secret (a canary) that exists nowhere else.
If anyone later uses that secret, the message given to that tool has leaked, either at the tool or at a company the tool passes messages to.
The results go to a public leak board and a block list.

## 2. Problem

- People and employees type passwords, code, health questions and ID numbers into AI tools.
- Some tools copy, share or lose that data, and the user cannot see it happen.
- Known cases: a browser extension collected the AI chats of 8 million users (Dec 2025); the app Chat & Ask AI exposed 300 million messages (Feb 2026); Dragos caught 3 breached AI providers with canaries (Nov 2026).
- Each case was found late, by one researcher, as a one-time study. Nobody tests the small third-party tools continuously.

## 3. Goals

1. Detect, with proof, third-party AI tools that leak user prompts.
2. Show which servers and companies each tool's page or extension sends a prompt to, from the first day of testing. What the tool's own server does with the prompt afterwards cannot be seen this way; only canaries cover that.
3. Publish results that ordinary people can read and security teams can use to block tools.
4. Give tool makers and app stores evidence they can act on.

## 4. Not goals

- It does not block anything on a user's device.
- It does not protect messages already sent.
- It does not test the 9 big chatbots (ChatGPT, Gemini, Claude and others) or developer API providers; earlier studies cover those.
- It never logs in to an attacker's system, never uses stolen data, and never attacks a tool.
- It never says a tool is "safe".

## 5. Users

| User | What they need | What they get |
| --- | --- | --- |
| Ordinary person | "Can I trust this free AI tool?" | Public leak board in plain language |
| Company security team | "Which AI tools should we block?" | Block list file (extension IDs, domains, app names, bot names) |
| Tool maker | Early warning of a leak or breach | Private evidence report before anything is published |
| App store or platform | Proof to remove a bad tool | Evidence report |
| Researcher or journalist | Data they can check | Open data export of findings |

## 6. How it works

1. Bait maker creates a unique fake secret for one message.
2. Robot user sends a normal-looking message with that secret to one tool.
3. Watcher records which servers the tool's page or extension sends the message to right away.
4. Alarm fires if anyone uses the secret later, and is matched to the exact tool and message.
5. Analysis writes a plain summary of what happened.
6. Maker is told first; after the waiting period the finding is published.

## 7. Requirements

Priority: M = must have for version 1.0, S = should have, L = later.

### 7.1 Bait maker

| ID | Requirement | Priority |
| --- | --- | --- |
| B1 | Create a unique bait for every message: a secret link, a fake login (user and password for a fake server), and a fake AWS key; a unique DNS name is added where the receiver supports it | M |
| B2 | Each bait is sent to exactly one tool, exactly once, and is never reused | M |
| B3 | Bait is harmless: fake keys open empty accounts, fake servers hold no data, no real person's details are used | M |
| B4 | Keep control bait that is sent to nobody; if control bait ever fires, our own storage has leaked and all results stop being trusted | M |
| B5 | The AI model that writes the message text never sees the bait; the bait is inserted afterwards | M |

### 7.2 Robot user

| ID | Requirement | Priority |
| --- | --- | --- |
| R1 | Send messages to free AI chat websites that need no login | M |
| R2 | Send messages to Telegram AI bots | M |
| R3 | Test AI browser extensions inside an isolated browser: bait typed on a stand-in page, and in the extension's own chat where that can be used | M |
| R4 | Test Android AI apps on an emulator | L |
| R5 | Messages look like real user messages and differ each time (written by an AI model) | S |
| R6 | Low volume: at most 10 messages per tool per day, and fewer where a tool states a lower limit; no CAPTCHA bypass; no fake accounts | M |
| R7 | Adding a new tool needs only a small adapter, not changes to the core | M |
| R8 | A broken adapter is detected and reported, and does not stop other tools | M |

### 7.3 Watcher and alarms

| ID | Requirement | Priority |
| --- | --- | --- |
| W1 | Record every server the test browser contacts while the message is sent, and whether the bait appears in that traffic | M |
| W2 | Run the fake servers that the bait points to (web, login page; SSH and others later) and log every access | M |
| W3 | Receive AWS key alerts and link them to the bait | M |
| W4 | Match every alarm to one tool, one message, one time; store IP address, network, country, client and timing | M |
| W5 | Give every access a class: a fetch by the platform, an expected fetch (the tool opens the link while answering), an unclear access, a delayed access, or any use of a password or key. Events after a disclosure, control alarms and self-tests have classes of their own; all eight are in EVIDENCE-RULES.md section 2 | M |
| W6 | Notify the owner within 15 minutes of an alarm | S |
| W7 | For Telegram, include a control bot we own, to rule out a leak in Telegram itself | M |
| W8 | Run a daily self-test: bait that we open ourselves must show up as an alarm | M |

### 7.4 Analysis

| ID | Requirement | Priority |
| --- | --- | --- |
| A1 | Give each tool one of the result levels in section 8 | M |
| A2 | Write a plain-language summary of each incident (what was sent, what was used, when, from where) | S |
| A3 | Find which model or provider is behind a wrapper tool | L |

### 7.5 Outputs

| ID | Requirement | Priority |
| --- | --- | --- |
| O1 | Public leak board: tool name, result level, dates, evidence summary, number of tests | M |
| O2 | Block list file for security teams (JSON and CSV) | M |
| O3 | Private evidence report for the tool maker and the app store | M |
| O4 | Open data export of all published findings | S |
| O5 | Leak board in English, Tamil and Hindi | L |

## 8. Result levels and evidence rules

| Level | Meaning | Evidence needed |
| --- | --- | --- |
| Leak proven | Someone used bait that only this tool received | A fake password or key was used; control bait is silent |
| Prompts retained | Messages sent to this tool were kept, and a link in them was opened later by a person or a program | A link was opened more than 24 hours after the message, on two different baits, on different days |
| Shares prompts | The tool's page or extension sends the prompt straight to another company | The bait text appears in traffic from our test browser to a domain the tool does not own, in two separate runs |
| No alarm so far | Nothing seen in tests up to the board date | At least 30 days of tests up to the board date; shown with the number of tests and both dates; never called "safe" |
| Result pending | No result can be shown yet | Fewer than 30 days of tests up to the board date (one rare exception is in EVIDENCE-RULES.md section 3) |
| Not testable | Login, CAPTCHA, payment or a bot block stops the test | Stated as such |

The board date is 7 days plus one waiting period before today. The board shows test results only up to that date. A finding made after the board date changes nothing on the board until it is published, so the board gives no hint while the maker has time to answer.

"Shares prompts" covers only what leaves our test browser. What a tool's own server passes on to other companies cannot be seen in traffic.

Every published claim must be reproducible from stored evidence: the message, the bait, the traffic capture and the alarm log.
The exact rules are in EVIDENCE-RULES.md.

## 9. Disclosure policy

1. The tool maker gets the evidence report first. Only part of each bait value is shared.
2. Waiting period before the tool is named in public: 30 days (proposed; see open decisions).
3. If stolen bait is in active use, the app store or platform is told at the same time as the maker.
4. The maker's reply, or silence, is recorded and shown with the finding. If the maker fixes the problem, the board says so.
5. Published text states only what the evidence shows.
6. The board runs behind by 7 days plus the waiting period (the board date in section 8). The 7 days are for checking an event and sending the report.

The full steps are in ETHICS-AND-LEGAL.md section 3.

## 10. Other requirements

- Safety: all tests run in an isolated browser or emulator, separate from personal accounts and files.
- Our own security: the bait database is the most sensitive part. If it leaks, innocent tools get blamed. It is encrypted, stays on one machine, and control bait checks it (B4).
- Privacy: the system stores no real user data. It stores attacker IP addresses as evidence; public pages show them partly masked.
- Cost: version 1.0 runs on free tools and free tiers. Optional extras: a domain name, and a rented server or VPN (see TECH-STACK.md).
- Reliability: tests run daily without manual work; a failed run is retried and logged.
- Legal: automated use can break a site's terms; volume stays low (R6). Naming tools in public needs a legal check first (open).

## 11. Success measures for version 1.0

- 50 tools tested daily for 30 days: 20 websites, 20 Telegram bots and 10 browser extensions.
- Every alarm is matched to exactly one tool and message.
- Control bait never fires.
- At least 5 tools with a "Shares prompts", "Prompts retained" or "Leak proven" result, each sent to its maker.
- Leak board and block list are public and update without manual work.

A leak is not guaranteed in 30 days. The "Shares prompts" results do not depend on one.

## 12. Releases

| Release | Contents | Check |
| --- | --- | --- |
| 0. Research | Read the earlier studies and their code; target list of 20 sites and 20 bots; legal questions listed; open decisions made | 5 sites confirmed before release 1; 20 sites and the decisions that releases 1 and 2 need before release 2; 20 bots and every other decision before the release that needs it (ROADMAP.md, release 0) |
| 1. One-day test | 5 websites, one bait link each, traffic capture, a control link and a self-test link | A report showing which companies each site's page sent the prompt to; the self-test alarm arrives |
| 2. Version 0.1 | Bait maker, alarms, 20 websites, daily runs, private report | 7 days of unattended runs |
| 3. Version 0.2 | Telegram bots, browser extensions | 20 bots and 10 extensions tested daily for 7 days |
| 4. Version 0.3 | AI-written messages, incident summaries | Summaries match the raw evidence |
| 5. Version 1.0 | Public leak board, block list, disclosure process, lawyer check | Section 11 met |
| Later | Android apps, more languages, provider tracing | |

The tasks of each release are in ROADMAP.md.

## 13. Risks

| Risk | Effect | Answer |
| --- | --- | --- |
| No bait is used for weeks | No "Leak proven" result | Traffic capture gives results from day one; run for months |
| Sites change and adapters break | Fewer tools tested | Small adapters, automatic breakage report (R8) |
| Wrong accusation | Harm to an honest tool, legal risk | Each bait goes to one tool only (B2), control bait, expected-fetch rule (W5), maker told first |
| Tools detect the robot | Tool behaves differently | Low volume, realistic messages |
| Thieves recognise free Canarytokens AWS keys without using them (RESEARCH.md section 3) | Leaks are missed; a silent AWS key means little | The fake login cannot be checked without trying it; own AWS keys later |
| An extension's own chat needs an account or payment | Only the stand-in page test is possible for it | Open decision 9; the stand-in page test needs no account |
| Legal complaint from a named tool | Takedown demand | Evidence-only wording, disclosure period, legal check before launch |

## 14. Open decisions

1. Final name.
2. Waiting period before naming a tool: 30 days (proposed), the 90 days often used for software bugs, or the 120 days in CERT-In's policy. The board date (section 8) follows this choice.
3. Fake servers: free Canarytokens plus a free Cloudflare Worker address (proposed), or our own domain and server.
4. Which AI model writes the messages: a free local model (proposed) or a paid API.
5. Legal check for publishing from India: not done yet. This includes whether to skip sites whose terms forbid automated use.
6. Whether the code is open source (proposed: yes, MIT), with the bait database kept private.
7. Where tests are sent from: the owner's laptop, or a rented server or VPN that hides the home address (see THREAT-MODEL.md).
8. How the bait database is encrypted.
9. Whether a tool that needs an account may be tested with one project account made with the owner's real details. Proposed: yes for browser extensions, as for Telegram; no for websites in version 1.0. A tool that needs payment stays "Not testable".

## 15. Earlier work this builds on

- Dragos, "Three breaches, endless leaks" (2026-11-19): canaries in 2 million prompts to API providers. https://www.dragos.com/blog/ai-supply-chain-security-canary-tokens
- IMDEA Networks, "Prompt like a Butterfly, Sting like a Tracker" (PoPETs): 9 big chatbots, traffic capture and canary links. https://dspace.networks.imdea.org/bitstream/handle/20.500.12761/2073/leakylm.pdf?sequence=1
- UC Davis, "Big Help or Big Brother?" (USENIX Security 2025): 9 AI browser extensions, traffic capture. https://github.com/Yash-Vekaria/genai-assistants
- Thinkst Canarytokens: free fake keys and links. https://canarytokens.org/

What is new here: continuous testing of the small third-party tools, bait with passwords and keys, and public results with a block list.
