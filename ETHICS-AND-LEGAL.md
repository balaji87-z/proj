# Ethics and legal

Last updated 2026-11-30.

This is not legal advice. It records the rules the project sets for itself and the legal questions found so far.
A lawyer must check sections 3 and 4 before any tool is named in public.

## 1. Principles

1. Act only as an ordinary user would. Send a message, read the answer.
2. Harm nobody. Bait is fake and opens nothing real.
3. Never touch anyone else's system. When bait is stolen and used, we only watch our own fake servers.
4. Tell the maker first.
5. Say only what the evidence shows.
6. Never say a tool is safe.

## 2. What the project does and does not do

| Allowed | Not allowed |
| --- | --- |
| Sending normal-looking messages to public tools, at low volume | Bypassing a CAPTCHA, login, paywall or rate limit |
| Using fake secrets made for this purpose | Using real people's names, numbers or documents |
| Recording our own traffic to the tool | Intercepting anyone else's traffic |
| Logging who accesses our fake servers | Logging in to, scanning or probing an attacker's or a tool's systems |
| Publishing findings after the waiting period | Publishing stolen data, or any other user's data seen by accident |
| Creating a Telegram account for the project under the owner's real phone number | Creating accounts with false identities |

Limits: at most 10 messages per tool per day, and fewer where a tool states a lower limit. A tool that blocks the test (login, CAPTCHA, payment or a bot block) is marked "Not testable" and left alone.
Whether to also skip tools whose terms forbid automated use is an open legal question (section 4). What the terms of each website say is recorded in TARGETS.md section 8 before bait is sent to it; none has been read yet.
Whether a browser extension that needs an account may be tested with one project account under the owner's real details is PRD open decision 9. Signing up means accepting the tool's terms by an explicit step, which makes the terms-of-service question in section 4 sharper.

If other people's data is ever seen by accident (for example a tool shows another user's chat), it is not saved, and the maker is told at once.

## 3. Disclosure

1. The maker gets a private evidence report: what was sent, when, what was used, from where. Only part of each bait value is shared, as Dragos did.
2. Waiting period before the tool is named: 30 days proposed. 90 days is common for software bugs, and CERT-In's own policy aims to resolve reports within 120 days, so 30 days is on the short side. This is PRD open decision 2. During the waiting period nothing changes on the board for that tool, because the board runs behind by 7 days plus the waiting period (EVIDENCE-RULES.md section 3).
3. If people are being harmed right now (stolen bait is in active use), the app store or platform is told at the same time as the maker.
4. The maker's reply, or silence, is recorded and shown with the finding.
5. A fix is recorded and shown.

Earlier work did the same. IMDEA told the affected providers and data protection authorities before publishing. Dragos told each provider and shared the unique strings to search for in their logs.

## 4. Legal questions found so far (India)

Each line is a first reading, not a lawyer's opinion, and needs a lawyer's confirmation.

| Topic | What I found | Open question |
| --- | --- | --- |
| Unauthorised access (IT Act 2000, sections 43 and 66) | These cover accessing a computer system without the owner's permission. The project only uses public tools as offered and reads its own fake servers | Does automated use against a site's terms count as "without permission"? |
| Defamation (Bharatiya Nyaya Sanhita, section 356) | Exception 1 says it is not defamation to state something true if it is for the public good. Source: https://indiacode.ecourtsindia.com/bns/section/356/ | Truth and public good must be shown with evidence. Is evidence-only wording enough, and what about civil claims? |
| Vulnerability disclosure (CERT-In policy) | CERT-In accepts reports, acknowledges within 72 working hours and aims to resolve within 120 days. It states that reporting does not exempt the reporter from the law. Source: https://www.cert-in.org.in/RVDCP.jsp | Should findings about tools used in India also go to CERT-In? |
| Public disclosure in practice | In August 2026 CERT-In asked a researcher to delay public posts, calling them premature. Source: https://dig.watch/updates/indian-cert-asks-teen-to-halt-public-disclosure | How long must the waiting period be to avoid that objection? |
| Personal data (Digital Personal Data Protection Act 2023) | The project stores IP addresses of whoever uses the bait | Are those personal data under the Act, and does a research or security purpose cover storing them? |
| Terms of service of each tool | Many sites forbid automated use. This is a contract matter | Is low-volume testing an acceptable risk, and should sites that forbid it be skipped? |
| Telegram | Automating a user account is done through Telegram's own API, which has terms: https://core.telegram.org/api/terms. Not read in full yet | Is messaging bots from a project account within those terms? |
| Tools and makers in other countries | Most targets are run from outside India | Which country's law applies to a public finding? |
| Fake AWS keys | Thinkst issues the free canary keys. Using our own AWS account for bait later needs a check of AWS rules | Does AWS allow keys made to be leaked? |

## 5. Before the first public finding

1. A lawyer has read sections 3 and 4.
2. The evidence report template has been reviewed.
3. The waiting period is decided.
4. A contact address for makers exists, with a promise to answer.
5. A correction and withdrawal process exists and is public.

## 6. Things the project will not do, even if they would help

- Use stolen bait to look inside an attacker's system.
- Test tools by signing up real people's details.
- Publish a finding to hit a deadline when a check in EVIDENCE-RULES.md has not passed.
- Take money from a tool maker to change, delay or remove a finding.
