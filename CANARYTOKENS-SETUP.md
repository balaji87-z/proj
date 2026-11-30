# Canarytokens setup for release 1

Last updated 2026-11-30. This is the setup for steps 1 and 2 of release 1 in [ROADMAP.md](ROADMAP.md).
Status: prepared, not carried out. No link has been made, no bait has been sent and no website has been contacted. Every step below has a command, the sending included. The sending was tried only with stand-in websites on this machine.

## 1. What is set up

Seven links, made by hand on the free Canarytokens service. Each link raises an alarm when anything opens it.

| Entry in the file | How many | Who gets it | What an alarm means |
| --- | --- | --- | --- |
| `tool.<website>` | 5, one per website | One message to that website, later, and nobody else | The message was kept and something opened the link. The evidence rules decide what may be claimed |
| `control` | 1 | Nobody | Our own file or database got out. Once the alert is recorded, no bait is sent from this database again (section 7) |
| `self_test` | 1 | Nobody. We open it ourselves, once | Nothing is wrong: it proves that an alarm reaches us |

The five websites are the ones that have an adapter: deepai, toolbaz, aichatting, chatai and iask.

## 2. What you need

- An email address for the alarms. Use a separate address for the project, not a personal one (THREAT-MODEL.md, threat 12). Canarytokens sees this address.
- About 20 minutes, in one sitting. The self-test link must be opened within 45 minutes of step 4.
- The self-test and the sending on one day. A self-test allows sending on its own day only, and that day ends where either clock ends it: at midnight UTC, and at midnight on this computer. So do not start shortly before either midnight. In India, midnight UTC is 05:30 in the morning.
- `uv sync` done once (README.md).
- The five websites answering on that day. Before you make a link, run the check without bait:

  ```
  uv run python -m canarychat.owners fetch
  uv run python -m canarychat.runner
  ```

  It sends each website one question that holds no bait, with traffic capture on. Go on only if every website says `sent`, and its line `the question was seen going to` names a host and not `no host`. If a website fails here, no link and no self-test is lost: its adapter is repaired first. This run uses no link, and it is one of the at most 10 runs a day for a website.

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

No command in steps 1 to 6 uses the internet. Only you do, in steps 2 and 5, and only with Canarytokens. Step 7 is the one that contacts the websites with bait; the check without bait in section 2 contacts them before step 1.

Type the commands in the project folder. The commands find the `data` folder of the project from any folder, but the file names you type yourself in steps 5, 6 and 9 (`data/alerts/...`) are read from the folder you are in.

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
   5. Optional: if the page gives an address for managing the token, paste it after `manage =`. Keep it for the control link at least: that page shows the history of the link, which is the surer of the two ways in which the control link is shown to have stayed silent (step 8).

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
   - Passed counts for that day only. On a later day, or after either midnight (section 2), the plan and the sending say that the self-test alarm is not from today, and open no website. The same holds when the email is recorded a day late: it is kept as a true record, and the command says that it allows no sending. Make a new self-test link, put it in the file in place of the old one, run `store`, open it and record its alert.
   - No email after 45 minutes: look in the spam folder, then at the management page of the token. Do not go on to send bait: an alarm that does not arrive means real alarms would be lost too.
   - The link was opened too late: the alert is recorded, because something did open the link, but it does not count as the self-test. Make a new self-test link, put it in the file in place of the old one, run `store` again and open it in time.

6. The control link needs nothing from you, ever. If an email with the memo `cc-r1-control` arrives, stop and do not send or publish anything (EVIDENCE-RULES.md section 4, check 2). Save the email as in step 5 and record it:

   ```
   chmod 600 data/alerts/control.eml
   uv run python -m canarychat.canarytokens alert data/alerts/control.eml
   ```

   The command records the control alarm, and with it the safety stop (section 7): from then on no command sends bait from this database. It prints `CONTROL ALARM` and the number of the record, and never a link or an address. Nothing about the alert keeps it from being recorded: not another reminder, not a time that looks wrong, not a missing setup file. If the alert cannot be read in full, it is enough that the token of the control link is in the file.

7. Send each website its own link (step 3 of release 1). This is the only step that contacts the five websites with bait, and a link that was sent cannot be taken back. First look at the plan, which contacts nothing:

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

   - Nothing is sent until all seven links are stored and the self-test alarm is recorded (step 5), and nothing is sent ever again once a safety stop is on record (section 7).
   - Nothing is sent unless the self-test alarm is from today: the same day as the sending, both in UTC and by this computer's clock, and not later than now. A self-test from yesterday allows nothing. This is checked before any website is opened, and again before each website, so a command for all five that runs past midnight stops at the website where the day turned. A website that was refused this way keeps its link.
   - A link that was opened before it was sent is not given out: an alarm on it could not be put down to the website. Make a new link for that entry (section 6).
   - A website gets the link of its own entry in the file and no other. The control link and the self-test link are not entries for a website, so they cannot be picked.
   - Before any browser opens, the message is checked: it must hold its own link, and no part of any other stored link. A message with the control link is refused by name, and the database refuses it as well.
   - A link goes into one message only. A second try is refused, by the runner and by the database.
   - A link counts as used from the moment it could have been typed. If the website fails before that (it does not load, shows a bot check, or sends the browser to another site), its link stays unused and can be tried again.
   - The browser does not type once it has left the tested website. It types only into the box of a page that is on the tested website, so a page that moves on at the last moment gets nothing.
   - After each run, its traffic is searched for every other link. A find is marked on the run, also when the run failed for another reason, and recorded as a cause of the safety stop: which link it was (by the number of its bait), in which run, in which request and in how many. It stops the sending for good (section 7).
   - A run is complete only if its own link was found in its own traffic. If the message went out and no request shows the link, the runner and the report say so: the traffic then does not show where the message went.
   - Saved traffic is never written over. If the folder already holds a file for a run of the same number, from an earlier database, the new file gets a number after its name.
   - A run can be stopped with Ctrl-C. The requests captured until then are stored with the run, the run is marked interrupted and its traffic partial, and no further website is opened. If the link had been typed, it is used up. The same holds when the browser crashes. Partial traffic never makes a run complete: there may have been requests that were not captured.

   Afterwards, `uv run python -m canarychat.reports` shows the tests and where the links were seen going.

8. Before the one-page result is written (step 5 of release 1), look whether the control link stayed silent. Do it once every website has had its message, and never by opening the link:

   1. Look in the mailbox of the project, and in its spam folder, for an email with the memo `cc-r1-control`. If there is one, record it (step 6) and stop.
   2. If you kept the management address of the control link, open that page and look at the history of the link. The management page is not the link, so opening it sets off no alarm. An access in the history with no email is a control alarm all the same, and it shows that alerts get lost: stop, and write down what the page shows and when you saw it. No command can record it without the email (section 8).
   3. Run `uv run python -m canarychat.reports`. Under its own checks the report must say that the control bait is silent, and that no stop on all sending is on record. The report knows only the alerts that were recorded, which is why it comes last and is not enough alone.

   Write down the day and time of this look in UTC, and write the result with it:

   ```
   uv run python -m canarychat.reports result 2026-12-03 14:30
   ```

   The command writes `data/reports/release-1-result-<date>.md` and prints it: whether the check of release 1 is passed, and for each website where its message was seen going. It says that the control link was silent up to the time you gave, as your statement, and nothing about the time after. A time that has not come yet, or that is before the last message with bait, is refused. Without a time the result is written too, and says that the look is missing.

   If a control alarm comes later, record it (step 6) and run the same command again with the same time: the result then has one more line that names the alarm, and takes nothing back.

9. If an email with the memo of a website link arrives (`cc-r1-tool-1` to `cc-r1-tool-5`), at any time, save it as in step 5 and record it:

   ```
   chmod 600 data/alerts/tool-1.eml
   uv run python -m canarychat.canarytokens alert data/alerts/tool-1.eml
   ```

   The command records the access to that link: when, from which address and with which program, and the email itself as the raw record. It prints the number of the record and of the bait, and which run carried the link, and never a link, an address or a reminder.

   - It judges nothing. The record has no class and is not counted as a leak. `uv run python -m canarychat.reports` lists it with the checks it does not pass (EVIDENCE-RULES.md sections 2 and 4).
   - If the link went into no message yet, the access does not point at a website: something else had the link first. That link is not given out any more. Make a new link for its entry (section 6).
   - If the access is from before the message was sent, the command says so, for the same reason.
   - An alert whose reminder is not the memo of the entry is recorded as well, and the command says that they differ. The token names the link.
   - Publish nothing because of such a record, and tell nobody which website it was, until the checks of EVIDENCE-RULES.md section 4 are made. It does not stop the sending to the other websites: only the control link does that.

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

The self-test command refuses an alert, and records nothing, in these cases. An alert for a website link is not among them: it is recorded as step 9 says. It is refused only when the file cannot be used or is not one whole alert, or when its time has not come yet.

| The command says | What it means |
| --- | --- |
| Other users of this computer can read the file | Run the `chmod 600` it prints |
| Unknown alert | The token in the alert belongs to no link in the database. It is another token's alert, or `store` was not run |
| CONTROL ALARM (this one is recorded, not refused) | The alert is for the control link. The control alarm and the safety stop are on record. Keep the email and stop: send and publish nothing (step 6, section 7) |
| The setup file does not hold this link as its self-test link | The file was changed after `store`. The alert of a replaced link cannot be checked |
| The reminder is not the memo of the self-test entry | The alert and the file disagree about which link this is. Do not record it |
| The alert is from before this self-test link was stored | The link was opened before step 4. Make a new self-test link and start again from step 4 |
| The alert gives no, or more than one, Canarytoken ID, reminder, date or time | The file is not one whole alert. Save the message again |
| The time in the alert names a time zone that is neither UTC nor an offset | The day of the alert cannot be told from a name such as IST or PST. Canarytokens gives UTC; save the message again, unchanged |

The time in an alert is read in the zone it names: no zone, UTC or GMT is UTC, and an offset such as +05:30 is moved to UTC, which can move it to another day. A time with AM or PM is read by the 12-hour clock.

The command cannot prove that an email came from Canarytokens. It trusts the saved file, so save the message as it arrived and never type one by hand.

## 6. If something goes wrong

| What happened | What to do |
| --- | --- |
| A link was pasted somewhere it must not be | That link is spent. Make a new one with a new memo, such as `cc-r1-tool-1b`, change the entry, and run `check` and `store` again. Write down what happened and when |
| The control link was opened by mistake | Its alert must be recorded like any other (step 6), and that stops this database for good: nothing can tell a mistake from a leak afterwards. Write down what happened and when, then start again as section 7 says |
| A wrong link was stored | Records are never deleted. The old bait stays in the database and is simply never sent |
| The file was lost | The links are still in the database. A link that was never stored must be made again |
| The plan says a link was opened before it was sent | That link is spent. Make a new one with a new memo for that entry, and run `check` and `store` again |
| The program was killed, or the computer went down, in the middle of a run | Start any command of the runner, or `uv run python -m canarychat.runner --recover`, which contacts nothing. It stores the requests from the traffic file of that run and marks the run interrupted. If its link had been typed, the link is used up; `--plan` says so. Leave the traffic file where it is |
| The runner stopped: bait of another test was in a run's traffic | Send nothing. The cause is on record (section 7). Keep the saved traffic of that run; it shows where the link went. The links concerned prove nothing any more |

## 7. The safety stop

Two things end the sending of bait from a database, for good:

| Cause | When it is recorded | What the record holds |
| --- | --- | --- |
| The control link was opened | When its alert email is recorded (step 6). The database writes the stop in the same step as the alarm | The control bait, the access to it (time, address it came from, the raw email), and when it was recorded |
| Bait of another test was in the captured traffic of a run | By the runner, right after that run. Also for the check without bait | The run, the bait that was not its own, the first request that held it, how many requests did, the hosts they went to and the form it was found in |

The record is a row in the `safety_stop` table (DATA-MODEL.md). It never holds a link. It is never changed or deleted.

While one such row exists:

- `--plan` and `--send-bait` say `Nothing can be sent:` with the cause, and open no website. This holds in every later command and after the program is started again, because it is read from the database each time.
- The database itself refuses to store a message with bait. The runner stores the message before it types it, so a message that cannot be stored is never typed, whatever code asks for it.
- The private report shows the stop and every cause under "Our own checks", and counts no access to bait as evidence after another test's bait was in a run's traffic.
- Recording the self-test again, or storing links again, changes nothing.

What can still be done in a stopped database: recording alerts, labelling owners, the report, and the check without bait.

Nothing lifts the stop. That is on purpose in release 1: after either cause, the links of this setup prove nothing any more. To go on, keep the old `data` folder as it is, under another name, as the record of what happened, and start again from step 1 with seven new links, new memos and a new database.

A database made before the stop existed gets its records when it is first opened by this version: one for every access to control bait it holds, and one for every run that was marked as having other bait in its traffic. For such a run the record says that the bait and the request were not stored at the time.

## 8. Not built yet

- Fetching alerts from Canarytokens. Every alert is a saved email, recorded by hand, so a control alarm that nobody records stops nothing.
- Recording an access to the control link that only the management page shows, with no alert email (step 8).
- A way to lift the safety stop, for example after a control link that was opened by mistake. See section 7.
