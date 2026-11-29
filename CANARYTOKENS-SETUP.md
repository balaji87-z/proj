# Canarytokens setup for release 1

Last updated 2026-11-29. This is the setup for steps 1 and 2 of release 1 in [ROADMAP.md](ROADMAP.md).
Status: prepared, not carried out. No link has been made, no bait has been sent and no website has been contacted. Every step below has a command, the sending included. The sending was tried only with stand-in websites on this machine.

## 1. What is set up

Seven links, made by hand on the free Canarytokens service. Each link raises an alarm when anything opens it.

| Entry in the file | How many | Who gets it | What an alarm means |
| --- | --- | --- | --- |
| `tool.<website>` | 5, one per website | One message to that website, later, and nobody else | The message was kept and something opened the link. The evidence rules decide what may be claimed |
| `control` | 1 | Nobody | Our own file or database got out. Results are not trusted until the cause is found |
| `self_test` | 1 | Nobody. We open it ourselves, once | Nothing is wrong: it proves that an alarm reaches us |

The five websites are the ones that have an adapter: deepai, toolbaz, aichatting, chatai and iask.

## 2. What you need

- An email address for the alarms. Use a separate address for the project, not a personal one (THREAT-MODEL.md, threat 12). Canarytokens sees this address.
- About 20 minutes, in one sitting. The self-test link must be opened within 45 minutes of step 4.
- `uv sync` done once (README.md).

## 3. Rules that keep the bait worth something

A link proves something only while it exists in exactly the places we know about (EVIDENCE-RULES.md section 4, check 4).

1. A link lives in three places only: Canarytokens, the file `data/canarytokens.toml`, and the database after step 4.
2. Never put a link into a chat, an email, a notes app, a search box or a browser's address bar. Each of them can open the link or keep a copy.
3. Never give a link to an AI assistant, and that includes one that helps with this project. What the commands below print holds no link, so that output can be shared.
4. Copy a link with the copy button on the Canarytokens page, and paste it straight into the file, in a plain text editor.
5. Never open the control link. Not even once, to try it.
6. Never open a website link, and never paste one anywhere. The runner puts it into one message in step 7.
7. Open the self-test link once, yourself, and only in step 5.
8. No screenshot of a page that shows a link. Keep the project folder out of folders that sync to a cloud.
9. After the last paste, copy some other text, so that no link stays on the clipboard.

## 4. Steps

No command in steps 1 to 6 uses the internet. Only you do, in steps 2 and 5, and only with Canarytokens. Step 7 is the one that contacts the websites.

1. Write the empty file:

   ```
   uv run python -m canarychat.canarytokens init
   ```

   It writes `data/canarytokens.toml`, readable by you only. The `data` folder is never committed. An existing file is never replaced.

2. Make the seven links. For each entry in the file, from top to bottom:

   1. Go to https://canarytokens.org/ and choose the kind "Web bug" (a URL token).
   2. Enter the project's email address.
   3. As the reminder, enter the `memo` of the entry, exactly as the file has it, for example `cc-r1-control`. The alert email quotes it. The memos do not name the websites, so Canarytokens does not learn which tools are tested.
   4. Create the token, copy the link it gives, and paste it between the quotes after `link =` of that entry.
   5. Optional: if the page gives an address for managing the token, paste it after `manage =`. That page shows the history of the link, which is how the control link is shown to have stayed silent.

   A link looks like `http://canarytokens.com/<some words>/<25 letters and digits>/<a file name>`. Keep it exactly as given.

3. Check the file:

   ```
   uv run python -m canarychat.canarytokens check
   ```

   It names every entry and says `ready` or what is wrong. It stores nothing. When all seven are ready, it ends with:

   ```
   Ready: 5 website links, 1 control link and 1 self-test link. Nothing was stored and nothing was sent.
   ```

4. Store the links as bait in the database:

   ```
   uv run python -m canarychat.canarytokens store
   ```

   It stores the control link first and the self-test link last, and prints the time by which the self-test link must be opened. Running it again changes nothing.

5. Self-test (step 2 of release 1):

   1. Before the time that step 4 printed, open the self-test link once, in a private browser window, and close the window.
   2. Wait for the alert email with the memo `cc-r1-self-test`.
   3. Save that email as a file in `data/alerts/`, which is never committed. Save the whole message, not a screenshot. In Gmail that is "Download message" in the menu of the message; in Apple Mail it is File, Save As, with the format "Raw Message Source". The names in your mail program may differ. If it cannot save a message, copy the whole text of the alert into a plain text file. Do not change anything in it.
   4. Make the file private and record it:

      ```
      mkdir -p data/alerts
      chmod 600 data/alerts/self-test.eml
      uv run python -m canarychat.canarytokens self-test data/alerts/self-test.eml
      ```

   The command reads the token in the alert and finds the stored link that holds it. It records the alert only if that link is the stored self-test bait, the setup file holds the same link as its self-test entry, the reminder in the alert is the memo of that entry, and the time is not before the link was stored. It uses no internet and prints no token, link or address. When all is well it ends with:

   ```
   Receiver self-test of 2026-12-03: passed. Keep the saved email; it is the raw record.
   ```

   - Passed: the alarm path works, and the private report shows the self-test of that day as passed. The saved email is kept inside the event as its raw record.
   - Given the same email again, in the same or another saved form, the command adds nothing and says so.
   - No email after 45 minutes: look in the spam folder, then at the management page of the token. Do not go on to send bait: an alarm that does not arrive means real alarms would be lost too.
   - The link was opened too late: the alert is recorded, because something did open the link, but it does not count as the self-test. Make a new self-test link, put it in the file in place of the old one, run `store` again and open it in time.

6. The control link needs nothing from you, ever. If an email with the memo `cc-r1-control` arrives, stop and do not send or publish anything (EVIDENCE-RULES.md section 4, check 2).

7. Send each website its own link (step 3 of release 1). This is the only step that contacts the five websites, and a link that was sent cannot be taken back. First look at the plan, which contacts nothing:

   ```
   uv run python -m canarychat.runner --plan
   ```

   It says what stops the sending, if anything, and for each website whether its link is stored and unused. Then send to one website, or to all five one after the other:

   ```
   uv run python -m canarychat.runner --send-bait deepai
   uv run python -m canarychat.runner --send-bait all
   ```

   For each website the runner opens a new browser with traffic capture on, types one hand-written message that holds that website's link, reads the answer, and saves the message, the answer and the traffic with the run. It prints the run, the result and the hosts the link was seen going to. It never prints a link or an answer.

   What keeps the links apart:

   - Nothing is sent until all seven links are stored, the self-test alarm is recorded (step 5) and no control alarm exists.
   - A link that was opened before it was sent is not given out: an alarm on it could not be put down to the website. Make a new link for that entry (section 6).
   - A website gets the link of its own entry in the file and no other. The control link and the self-test link are not entries for a website, so they cannot be picked.
   - Before any browser opens, the message is checked: it must hold its own link, and no part of any other stored link. A message with the control link is refused by name, and the database refuses it as well.
   - A link goes into one message only. A second try is refused, by the runner and by the database.
   - A link counts as used from the moment it could have been typed. If the website fails before that (it does not load, shows a bot check, or sends the browser to another site), its link stays unused and can be tried again.
   - The browser does not type once it has left the tested website. It types only into the box of a page that is on the tested website, so a page that moves on at the last moment gets nothing.
   - After each run, its traffic is searched for every other link. A find is recorded as a fault of the run, also when the run failed for another reason, and it stops the sending: in that command and in every later one, until the cause is found (section 6).
   - A run is complete only if its own link was found in its own traffic. If the message went out and no request shows the link, the runner and the report say so: the traffic then does not show where the message went.
   - Saved traffic is never written over. If the folder already holds a file for a run of the same number, from an earlier database, the new file gets a number after its name.

   Afterwards, `uv run python -m canarychat.reports` shows the tests and where the links were seen going.

## 5. What the check refuses

| The check says | What to do |
| --- | --- |
| The file does not exist | Run `init` |
| Other users of this computer can read it | `chmod 600 data/canarytokens.toml` |
| It is not valid TOML | Look at the line it names; a quote is usually missing |
| An entry is missing, or the file does not have 5 website links | Compare with `src/canarychat/canarytokens.example.toml` |
| It has no link yet | Make the link for that entry |
| Its link is not on canarytokens.com | Paste the link from the Canarytokens page, not the address of the page itself |
| Its link does not hold exactly one token | The link was cut off or changed while copying; copy it again |
| It has the same link as another entry | One link was pasted twice. The words around the token do not make a link different |
| It has the same memo as another entry | Give every entry its own memo |
| Its memo is not shown: it looks like a link or a token | A link was pasted after `memo =`. Put the link after `link =` and the short reminder after `memo =`. The check never prints such a memo |
| An entry or a field has a name that is not shown | Something that is not a name, perhaps a link, stands where a name belongs. Compare with `src/canarychat/canarytokens.example.toml` |

`store` refuses, and stores nothing, in these cases:

| The command says | What to do |
| --- | --- |
| Its link is already in the database as other bait | A link was pasted under the wrong entry, for example the control link under a website. Put each link back under its own entry |
| The token of its link is already in the database inside another link | The link was changed after it was stored, or one token was pasted twice with other words around it. Paste the link exactly as Canarytokens gave it, or make a new one |

The self-test command refuses an alert, and records nothing, in these cases:

| The command says | What it means |
| --- | --- |
| Other users of this computer can read the file | Run the `chmod 600` it prints |
| Unknown alert | The token in the alert belongs to no link in the database. It is another token's alert, or `store` was not run |
| This alert is for the CONTROL link | The control link was opened. Keep the email and stop: send and publish nothing (step 6) |
| This alert is for a website link | Keep the email. Recording such an alert is not built yet |
| The setup file does not hold this link as its self-test link | The file was changed after `store`. The alert of a replaced link cannot be checked |
| The reminder is not the memo of the self-test entry | The alert and the file disagree about which link this is. Do not record it |
| The alert is from before this self-test link was stored | The link was opened before step 4. Make a new self-test link and start again from step 4 |
| The alert gives no, or more than one, Canarytoken ID, reminder, date or time | The file is not one whole alert. Save the message again |

The command cannot prove that an email came from Canarytokens. It trusts the saved file, so save the message as it arrived and never type one by hand.

## 6. If something goes wrong

| What happened | What to do |
| --- | --- |
| A link was pasted somewhere it must not be | That link is spent. Make a new one with a new memo, such as `cc-r1-tool-1b`, change the entry, and run `check` and `store` again. Write down what happened and when |
| The control link was opened by mistake | The same: a new control link with a new memo. An alert for the old memo is then explained by your note |
| A wrong link was stored | Records are never deleted. The old bait stays in the database and is simply never sent |
| The file was lost | The links are still in the database. A link that was never stored must be made again |
| The plan says a link was opened before it was sent | That link is spent. Make a new one with a new memo for that entry, and run `check` and `store` again |
| The runner stopped: bait of another test was in a run's traffic | Send nothing. Keep the saved traffic of that run; it shows which link was there and where it went. The links concerned prove nothing any more. No command clears this: the next step is decided by a person, and starting again means new links and a new database |

## 7. Not built yet

- Recording an alert for the control link or for a website link. The self-test command refuses both and says which of the two it is.
- Fetching alerts from Canarytokens. Every alert is a saved email, recorded by hand.
- A way to record that the cause of a control alarm or of other bait in a run's traffic was found. Until then both stop all sending for good, in that database.
