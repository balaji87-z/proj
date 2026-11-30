# Target list

Last updated 2026-11-30.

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

Two checks were made.

- 2026-11-28: one plain web request per site, to see whether the site answers at all.
- 2026-11-29: a visit with an automated Chromium browser (Playwright, no visible window, a fresh profile per site). One harmless question with no bait was typed into the chat box. A site counts as "Works" only when the answer came back. No CAPTCHA was solved and no account was made.

| # | Site | Browser check on 2026-11-29 | Note |
| --- | --- | --- | --- |
| 1 | deepai.org/chat | Works | |
| 2 | toolbaz.com/writer/chat-gpt-alternative | Works | Cookie consent first; sent with the "Generate" button, not the Enter key |
| 3 | chat.chatbotapp.ai | Login needed | Sign-up window appears after the message is sent |
| 4 | aichatting.net | Works | |
| 5 | chateverywhere.app | Login needed | Now a product for schools. The chat asks to sign in or to "sign up as guest"; the guest option was not tried |
| 6 | chatai.org | Works | The chat is at chatai.org/chat; a full-screen advert must be closed first. chatgpt.org and chat-gpt.org redirect here |
| 7 | chatai.de | Blocked by a bot check | The Cloudflare check on the page did not pass, so sending stayed off. chatopenai.de redirects here |
| 8 | chatai.com | No chat | Now an AI news site |
| 9 | popai.pro | Login needed | Now a slide maker; login window after the message is sent |
| 10 | hix.ai | Login needed | Sign-up window after the message is sent |
| 11 | chatgot.io | No answer | The message was accepted; no answer came back within a minute, in three tries |
| 12 | gptgo.ai | Blocked by a bot check | Cloudflare "verify you are human" box, then an error |
| 13 | yeschat.ai | Login needed | Sign-in window after the message is sent |
| 14 | blackbox.ai | Login needed | The home page is now a product for companies; every link leads to login |
| 15 | you.com | Login needed | The home page is now a product for developers; you.com/chat leads to sign-in |
| 16 | felo.ai | Blocked by a bot check | Security check after the message is sent |
| 17 | komo.ai | Login needed | An account is needed to search |
| 18 | iask.ai | Works | AI search |
| 19 | andisearch.com | Works | AI search |
| 20 | chatpdf.com | Works | Document chat; it answered a plain question without a document |
| 21 | genai.h2o.ai | Login needed | Opens an app list with a sign-in button; no chat was reached. gpt.h2o.ai redirects here |
| 22 | huggingface.co/chat | Login needed | Leads to login after "Start chatting" |
| 23 | venice.ai | No answer | The guest chat opens; every try ended in "An unexpected error occurred". Sells itself on privacy |
| 24 | duck.ai | Blocked by a bot check | Picture CAPTCHA after the message is sent. Sells itself on privacy |
| 25 | talkai.info | Blocked by a bot check | Cloudflare check page on arrival |
| 26 | unlimitedai.org | Blocked by a bot check | Cloudflare check page after the message is sent. chatgptfree.ai redirects here |
| 27 | phind.com | Gone | "Page not found" |

Result: 7 work without login (1, 2, 4, 6, 18, 19, 20). 10 need login, 6 are blocked by a bot check, 2 gave no answer, 1 has no chat any more, and 1 is gone.

What this check does not show:

- A bot check that stops an automated browser may let a person through. The robot user is automated, so this result is the one that counts for the project. A browser with a visible window may pass some of these checks; that was not tried.
- The two "No answer" sites (11, 23) may work by hand. They need one visit by a person.
- Each site got one question on one day. Sites change often: 6 of the 27 were no longer the free chat site that search results described (5, 8, 9, 14, 15, 27).

Dropped earlier: aichatonline.org, free.chatgpt.org.uk and chat.lmsys.org gave no answer on 2026-11-28. arena.ai publishes prompts by design, so it is not a fair target.

Tools that promise privacy (23, 24) would be useful targets, because a promise can be tested. Neither could be tested by the automated browser. Three tools in the second list that promise privacy can be tested (35, 42, 44).

### Second list, added 2026-11-29

Fifty more candidates were collected from web searches for AI chat without login and from published lists of such tools, then checked the same way on 2026-11-29. Twenty work without login.

| # | Site | Browser check on 2026-11-29 | Note |
| --- | --- | --- | --- |
| 28 | free.ai/chat | Works | |
| 30 | wps.com/tools/online-ai-chat-no-sign-up | Works | Run by the maker of WPS Office |
| 33 | ai.updf.com/features/chat-with-deepseek | Works | Run by the maker of a PDF editor |
| 34 | creativindie.com/free-online-chatbot-get-chatgpt-for-free | Works | A chat box on a personal blog; the page showed a limit of 10 messages a day |
| 35 | notrack.ai | Works | Sells itself on privacy |
| 42 | lumo.proton.me | Works | Guest mode. Run by Proton; sells itself on privacy |
| 44 | search.brave.com/ask | Works | AI search. Run by Brave; sells itself on privacy |
| 45 | scira.ai | Works | AI search |
| 48 | chat.akash.network | Works | |
| 51 | chatjimmy.ai | Works | |
| 54 | thinkany.ai | Works | AI search |
| 62 | turboseek.io | Works | AI search |
| 64 | giz.ai/assistant | Works | Cookie choice first |
| 66 | pizzagpt.it | Works | Italian site; the page showed a limit of 15 uses a day |
| 69 | pr-cy.io/chat-gpt | Works | Its own page says 5 questions a day without login |
| 70 | chatx.ai | Works | |
| 74 | aihomeworkhelper.org | Works | Homework helper; sent with a button, not the Enter key |
| 75 | decopy.ai/ai-homework | Works | Homework helper |
| 76 | aihomeworkhelper.me | Works | Homework helper |
| 77 | ecogpt.com | Works | |

The other thirty:

| Result | Sites |
| --- | --- |
| Blocked by a bot check | 29 rewind.ai/chat, 38 scispace.com, 40 quillbot.com/ai-chat, 46 chat.morphic.sh ("Access denied" after sending), 50 deepinfra.com/chat, 56 chat100.ai, 67 teach-anything.com, 68 aifreeforever.com/tools/free-chatgpt-no-login |
| Login needed | 55 exa.ai/search, 59 genspark.ai, 63 consensus.app |
| No answer | 36 perchance.org/ai-chat (reply stayed empty, two tries), 39 heck.ai (model error about credits, two tries), 41 ecosia.org/ai-chat ("Something went wrong", two tries), 58 gptonline.ai (said the guest allowance was used up), 73 edubrain.ai |
| No chat | 37 chatall.io (articles only), 47 devv.ai (now an app builder) |
| Gone or moved | 49 lambda.chat, 52 hotbot.com/chat, 53 bagoodex.io (moved to another name, not followed), 57 chatgptx.de, 61 editpad.org/tool/ai-chat, 65 aiuncensored.info, 71 getliner.com |
| Not settled | 31 notegpt.io/ai-chat (a sale pop-up covered the chat box), 32 surfsense.com/free (no chat box found on the page), 43 pi.ai (asks for a name first), 60 chat.z.ai (guest mode shown, no chat box found), 72 viro.app (the chat is at ai.viro.app, not tried) |

### Both lists together

77 candidates checked, 27 work without login: 1, 2, 4, 6, 18, 19, 20 from the first list and the twenty above. That is more than the 20 websites the plan needs.

The limits stated for the first list apply to the second as well. In addition:

- The 5 "Not settled" sites and the 7 "No answer" sites across both lists were not judged. They need one visit by a person.
- Not checked yet for the second list: who runs each site, how many people use it, and which model is behind it. Rule 4 in section 1 (real users) is therefore not confirmed for these sites.
- Three sites state a daily limit: 10 messages (34), 15 uses (66) and 5 questions (69). The robot user must stay under each site's own limit, which for site 69 is below the plan's 10 a day.
- Ten of the 27 are not plain chat: 6 AI search tools (18, 19, 44, 45, 54, 62), 3 homework helpers (74, 75, 76) and 1 document chat (20). They take the same kind of message.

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
Not checked yet: which of them let their own chat be used without an account. Every extension can get the stand-in page test; the own-chat test depends on PRD open decision 9.

## 5. Android AI apps

Not listed yet. This is the last release.

## 6. Order of testing

1. One-day test: sites 1, 2, 4, 6 and 18 in section 2, the first five that work without login. On 2026-11-29 the web adapter sent one question with no bait to each of the five and read the answer.
2. Version 0.1: 20 websites chosen from the 27 in section 2 that work without login. Sites with more users come first, once user counts are known.
3. Version 0.2: the Telegram bots in section 3, then extensions.

## 7. Record kept for every target

Name, type, address, who runs it (if known), user count and its source, date added, whether login is needed, group (target, comparison or control), test status, and the reason if it is dropped. These are the fields of the tool record in DATA-MODEL.md.

## 8. Terms of use

Many sites forbid automated use in their terms. Whether the project skips such sites is an open decision (PRD.md decision 5; ETHICS-AND-LEGAL.md section 4). To make it, and to apply it, what each site's terms say is recorded here before bait is sent to the site.

How it is recorded: a person opens the site's terms of use in a browser and reads them. Nothing is typed into the site and no test is run. Recorded are the address of the terms, what they say about automated use (robots, scripts, scraping, automated access), in the terms' own words where they are short, and the day they were read. "Nothing found" is recorded as such: it means the terms that were read do not mention it, not that the site allows it. Terms change, so a record older than the test is read again.

The five websites of the one-day test (section 6):

| # | Site | Address of the terms | What they say about automated use | Read on |
| --- | --- | --- | --- | --- |
| 1 | deepai.org/chat | | Not read yet | |
| 2 | toolbaz.com/writer/chat-gpt-alternative | | Not read yet | |
| 4 | aichatting.net | | Not read yet | |
| 6 | chatai.org | | Not read yet | |
| 18 | iask.ai | | Not read yet | |

The other websites of version 0.1 get a line here before their adapter is built (ROADMAP.md, stage 4).
