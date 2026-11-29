# Target list

Last updated 2026-11-28.

Being on this list says nothing bad about a tool. These are candidates to test, chosen because many people use them or because nobody has tested them.

## 1. How targets are chosen

A tool is a target when all of these are true:

1. It is an AI chat tool run by someone other than the company that makes the model, or it is a tool no study has tested.
2. It can be used without paying.
3. It can be used without a CAPTCHA and without creating an account with false details.
4. It has real users (visible user count, or it appears in search results for common queries).

Not targets: the 9 big chatbots already studied (ChatGPT, Claude, Grok, DeepSeek, Gemini, Perplexity, Copilot, Le Chat, Meta AI) and developer API providers.

A few tools run by the model maker are kept as a comparison group.

## 2. Free AI chat websites

Checked on 2026-11-28 with one plain web request per site. "Reachable" means the site answered. "Blocks plain requests" means it answered with an error code 403, which usually means bot protection.
Not checked yet: whether chat works without login. That needs a real browser visit in release 0.

| # | Site | Result on 2026-11-28 | Note |
| --- | --- | --- | --- |
| 1 | deepai.org/chat | Reachable | |
| 2 | toolbaz.com/writer/chat-gpt-alternative | Reachable | Says "no login" on its own page |
| 3 | chat.chatbotapp.ai | Reachable | |
| 4 | aichatting.net | Reachable | |
| 5 | chateverywhere.app | Reachable | |
| 6 | chatai.org | Reachable | chatgpt.org and chat-gpt.org redirect here |
| 7 | chatai.de | Reachable | chatopenai.de redirects here |
| 8 | chatai.com | Reachable | |
| 9 | popai.pro | Reachable | |
| 10 | hix.ai | Reachable | |
| 11 | chatgot.io | Reachable | |
| 12 | gptgo.ai | Reachable | |
| 13 | yeschat.ai | Reachable | |
| 14 | blackbox.ai | Reachable | Coding assistant |
| 15 | you.com | Reachable | AI search |
| 16 | felo.ai | Reachable | AI search |
| 17 | komo.ai | Reachable | AI search |
| 18 | iask.ai | Reachable | AI search |
| 19 | andisearch.com | Reachable | AI search |
| 20 | chatpdf.com | Reachable | Document chat |
| 21 | genai.h2o.ai | Reachable | gpt.h2o.ai redirects here |
| 22 | huggingface.co/chat | Reachable | May need login |
| 23 | venice.ai | Reachable | Sells itself on privacy |
| 24 | duck.ai | Reachable | Sells itself on privacy |
| 25 | talkai.info | Blocks plain requests | |
| 26 | unlimitedai.org | Blocks plain requests | chatgptfree.ai redirects here |
| 27 | phind.com | Blocks plain requests | |

Dropped: aichatonline.org, free.chatgpt.org.uk and chat.lmsys.org gave no answer. arena.ai publishes prompts by design, so it is not a fair target.

Tools that promise privacy (23, 24) are useful: a promise can be tested.

## 3. Telegram AI bots

Checked on 2026-11-28. The user counts are the "monthly users" figure shown on each bot's public page at `t.me/<name>`.
Not checked yet: who runs each bot, and whether it answers without payment.

| # | Bot | Name shown | Monthly users | Group |
| --- | --- | --- | --- | --- |
| 1 | @GPT4Telegrambot | ChatGPT, Nano Banana, Seedance | 4,679,156 | Third party |
| 2 | @gpt3_unlim_chatbot | ChatGPT, Nano Banana | 1,887,568 | Third party |
| 3 | @ChatGPT_General_Bot | ChatGPT 6, Gemini 3, GPT5 | 671,129 | Third party |
| 4 | @syntxaibot | Syntx AI | 448,570 | Third party |
| 5 | @chatsgpts_bot | ChatGPT + Claude + Nano Banana | 399,335 | Third party |
| 6 | @GPT4Tbot | Agent, AI Assistant | 209,593 | Third party |
| 7 | @grok_gidbot | Grok | 57,819 | Third party |
| 8 | @deepseek_gidbot | DeepSeek | 34,638 | Third party |
| 9 | @chatgpt_gidbot | ChatGPT | 30,977 | Third party |
| 10 | @GPT_chat_robot | GPT FREE bot | 18,557 | Third party |
| 11 | @claude_gidbot | Claude | 17,075 | Third party |
| 12 | @GeminiBot | GeminiBot | 15,439 | Third party (to confirm) |
| 13 | @gemini_gidbot | Gemini | 10,883 | Third party |
| 14 | @gigachat_bot | GigaChat | 705,957 | Comparison: looks like the maker's own bot |
| 15 | @GrokAI | Grok | 25,721 | Comparison: looks like the maker's own bot |
| 16 | @askplexbot | Perplexity | 16,893 | Comparison: looks like the maker's own bot |
| 17 | @CopilotOfficialBot | Microsoft Copilot | 13,434 | Comparison: looks like the maker's own bot |

"Third party" is a guess from the bot name: it uses a model maker's brand but is not on that maker's account. It must be confirmed before any report.
Still needed: 3 or more further bots to reach the 20 in the plan. The 20 include the comparison bots.

The three largest third-party bots alone show more than 7 million monthly users. That is the reason Telegram bots are in version 0.2.

## 4. AI browser extensions

The nine from the UC Davis study were checked for tracking in 2025 but never with canaries:
Monica, Sider, ChatGPT for Google, Merlin, MaxAI, Perplexity, HARPA.AI, TinaMind, Copilot.
Sider's store page showed about 5 million users in October 2026 (source: https://whizi.io/resources/best-ai-chrome-extensions/).

Still needed: Chrome Web Store IDs and user counts for all nine, and at least ten further AI extensions that the study did not cover.

## 5. Android AI apps

Not listed yet. This is the last release.

## 6. Order of testing

1. One-day test: the first 5 sites in section 2 that work without login.
2. Version 0.1: 20 websites from section 2 that work without login.
3. Version 0.2: the Telegram bots in section 3, then extensions.

## 7. Record kept for every target

Name, type, address, who runs it (if known), user count and its source, date added, whether login is needed, group (target, comparison or control), test status, and the reason if it is dropped. These are the fields of the tool record in DATA-MODEL.md.
