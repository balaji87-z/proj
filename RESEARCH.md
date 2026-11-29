# Research notes

Last updated 2026-11-29. This file records what earlier work did, what is still open, and what can be reused.
Every number below comes from the linked source. Nothing here was measured by this project.

## 1. Earlier work

### 1.1 Dragos: canaries in prompts to AI providers (2026-11-19)

Source: https://www.dragos.com/blog/ai-supply-chain-security-canary-tokens (author: HD Moore)

- What: about 2 million prompts, July to November 2026, each with a unique link and fake credentials, sent to AI providers and routers used by developers.
- Found:
  - Data from at least 3 providers was stolen. None of the 3 knew before being told.
  - Stolen AWS keys were tested within hours in some cases, then used to list storage and try to add users. One key was still in use three weeks later.
  - Resellers on an AI marketplace read customer prompts using normal logging. One person typed a stolen password by hand over SSH from a home connection.
  - "Zero Data Retention" was ignored in several cases. One link was posted in a company chat 24 days after the request.
- Method details worth copying:
  - Started with free Thinkst Canarytokens: every request carried an AWS key, a DNS name and a URL.
  - Later built a service that derives all bait for one prompt from one seed, and runs the fake services (DNS, web, git, SSH, databases, mail).
  - Every access is tied back to the exact prompt, model, route and privacy setting.
  - "Traceroute for AI": an image URL in the request shows who fetches it; slightly broken requests reveal each hop through nested error messages. About 2,000 routes traced.
  - When reporting to a provider, they shared only the first eight characters of a link.
- Not covered: consumer tools. Their service is private.
- Follow-up: Together AI published a notice about prompt leakage in June and July 2026 and said five tested credentials were Dragos canaries. https://www.together.ai/blog/security-event-prompt-leakage-for-requests-in-june-and-july-of-2026

### 1.2 IMDEA Networks: "Prompt like a Butterfly, Sting like a Tracker" (PoPETs 2027, experiments May 2026)

Source: https://dspace.networks.imdea.org/bitstream/handle/20.500.12761/2073/leakylm.pdf?sequence=1
Summary used for the canary numbers: https://jamilxt.com/blog/your-ai-chatbot-is-talking-to-advertisers-behind-your-back-what-a-new-tracking-study-found

- What: the 9 big chatbots (ChatGPT, Claude, Grok, DeepSeek, Gemini, Perplexity, Copilot, Le Chat, Meta AI). Web clients of all 9, Android apps of 8.
- How:
  - Web: Chrome with DevTools, HAR traces saved, sessions done by hand, fresh browser profile each time.
  - Android: APKs decompiled with Androguard; apps run on an instrumented Pixel 3a. The paper says mitmproxy plus Frida gives equivalent coverage.
  - They searched traffic for known values and their Base64, MD5, SHA-1 and SHA-256 forms.
  - Health-related prompts, repeated across guest, free and paid accounts and across cookie choices.
- Found:
  - Every service contacted at least one advertising or tracking company. 124 third-party domains, 44 organisations.
  - 6 of 9 web clients and 3 of 8 Android apps sent conversation links, titles, prompts or screenshots to third parties.
  - Canary links placed in chats and documents: for Grok, 70 activations from 70 IP addresses in 14 countries, hours to days later (from the summary above).
- Not covered: third-party tools; bait with passwords or keys; continuous testing.
- Reuse: the method of searching traffic for a known value in several encodings; the artifacts are on GitHub (link in the paper).

### 1.3 UC Davis: "Big Help or Big Brother?" (USENIX Security 2025)

Sources: https://arxiv.org/abs/2503.16586, https://engineering.ucdavis.edu/news/big-help-or-big-brother-uc-davis-study-reveals-alarming-browser-tracking
Code (MIT licence): https://github.com/Yash-Vekaria/genai-assistants

- What: 9 AI browser extensions: Monica, Sider, ChatGPT for Google, Merlin, MaxAI, Perplexity, HARPA.AI, TinaMind, Copilot.
- How: Chrome with a dedicated profile, all traffic through mitmproxy, saved as `.flow` files, parsed to CSV. Domains mapped to owners with DuckDuckGo Tracker Radar and labelled with the Disconnect list. About 30 minutes and 700 MB per extension.
- Found: some extensions sent the full page content to their servers. Merlin sent form inputs, including a social security number typed into a tax form. Merlin and TinaMind shared data with Google Analytics; HARPA.AI and MaxAI sent data to Mixpanel.
- Not covered: canaries; continuous testing.
- Reuse: the mitmproxy setup, `parse_flows_to_csvs.py`, and the two domain lists for telling first party from third party.

### 1.4 Other related work

| Work | What it is | Why it is not the same |
| --- | --- | --- |
| Thinkst Canarytokens, https://canarytokens.org/ | Free fake AWS keys, links, DNS names | A building block, not a testing system |
| Koi Security, Urban VPN case (Dec 2025), https://aviatrix.ai/threat-research-center/urban-vpn-2025-browser-extension-ai-chatbot-data-harvest/ | Found an extension collecting AI chats of more than 8 million users | Found by reading code, one case |
| Microsoft (2026-03-05), https://www.microsoft.com/en-us/security/blog/2026/03/05/malicious-ai-assistant-extensions-harvest-llm-chat-histories/ | Malicious AI assistant extensions stealing chat histories | Incident report, one campaign |
| "Identifying AI Web Scrapers Using Canary Tokens", https://arxiv.org/html/2605.13706v2 | Canaries on websites to identify AI crawlers | The opposite direction: websites watching AI |
| llm-canary, https://github.com/SiluPanda/llm-canary | Hidden canaries inside system prompts | Detects system prompt leaks, not user prompt leaks |

## 2. What is still open

1. Third-party tools that no study has tested: free AI chat websites, AI wrapper apps, Telegram AI bots, less-known extensions.
2. Bait with passwords and keys on consumer tools. IMDEA used links only.
3. Continuous testing with public results. All three studies were done once.
4. A block list that security teams can load.

Honest claim for this project: the first continuous, public canary test of third-party AI tools.
It is not the first canary test of AI chat.
A web search cannot prove nobody else is doing this.

## 3. Facts that shape the design

| Fact | Source | Effect on design |
| --- | --- | --- |
| Bait can be used within hours, or after 24 days | Dragos | Run for months; keep every bait alive; show "No alarm so far" only after 30 days |
| Attackers copied requests even when the provider rejected them | Dragos | A failed send still counts as sent; the bait is never reused |
| Providers' own crawlers open links from prompts, some of them days later | Dragos | Need the "expected fetch" and "unclear" classes; a link alone is weak evidence |
| A router forwarded traffic to an undisclosed company | Dragos | Report the whole chain when it can be seen |
| Canarytokens AWS key alerts arrive 2 to 30 minutes late | https://docs.canarytokens.org/guide/aws-keys-token | Time matching must allow for delay |
| Free Canarytokens AWS keys can be recognised without being used: the AWS account number can be read from the key ID, and the scanner TruffleHog carries a list of the Canarytokens accounts. Self-hosted and paid Canarytokens are not on that list | https://trufflesecurity.com/blog/canaries (2024-02-21) | A careful thief can skip these keys, so a silent AWS key means little. The fake login and, later, own AWS keys matter more |
| Telegram bot operators receive messages in plain text | https://avelina.ai/blog/best-ai-chatbot-telegram-2026 | Telegram bots are a valid target |
| Chat & Ask AI exposed 300 million messages | https://www.malwarebytes.com/blog/news/2026/02/ai-chat-app-leak-exposes-300-million-messages-tied-to-25-million-users | Wrapper apps matter, even if tested last |

## 4. Not yet researched

- The IMDEA GitHub artifacts: what exactly they contain.
- A way to create Canarytokens in bulk on the free site. Not confirmed. Self-hosting exists: https://github.com/thinkst/canarytokens-docker
- Whether AWS allows keys from an own account that are made to be leaked (see ETHICS-AND-LEGAL.md section 4). Own keys are the answer to the TruffleHog fact in section 3.
- How many of the candidate extensions let their own chat be used without an account.
- Chrome Web Store IDs and user counts for the UC Davis nine, and a list of at least ten further AI extensions.
- The legal questions listed in ETHICS-AND-LEGAL.md.
