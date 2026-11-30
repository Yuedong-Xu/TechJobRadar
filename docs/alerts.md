# Alerts

`make alert` sends each new open posting that matches your rules to Telegram, once.
`make run` does the same after every fetch and load.

## Set up Telegram (once, about 5 minutes)

1. In Telegram, open **@BotFather**, send `/newbot`, and follow the prompts. It answers with
   a token such as `123456789:AA...`.
2. Add the token to `.env` (gitignored): `TJR_TELEGRAM_BOT_TOKEN=<token>`. The token is a
   secret: anyone who has it can post as your bot.
3. Open your new bot in Telegram and send it any message.
4. Within 24 hours (Telegram keeps a bot's updates that long), run `make telegram-chat-id`.
   It prints your chat id.
5. Add the chat id to `.env`: `TJR_TELEGRAM_CHAT_ID=<chat id>`.
6. Run `make alert-preview` to see what would be sent, then `make alert`.

## Rules

The rules live in `config/alerts.yaml`, which is gitignored because it shows what you're
looking for. Start from `config/alerts.example.yaml`. A posting is sent when all four hold:

1. its title contains one of `roles`;
2. its title contains one of `levels` (an empty list accepts every level);
3. its title contains none of `exclude`;
4. one of the `places` switched on fits it:

| Switch | Fits a posting that |
|---|---|
| `canada` | is in Canada, or remote and open to people in Canada |
| `ontario` | names a place in Ontario: Toronto, Waterloo, Ottawa, "Oshawa, ON" ... |
| `remote_canada` | is remote and open to people in Canada |
| `remote_anywhere` | is remote, wherever it is open |

- Phrases match whole words in any case: "intern" finds "Data Intern" but not
  "Internal Tools". A phrase matches only as written, so list every spelling you want
  ("co-op" and "coop"; "software engineer" and "software engineering").
- Any mistake in the file (a misspelt key, an empty `roles`, every place off) stops the
  run with a message. Alerts never go out under rules that were only partly read.
- Check a change with `make alert-preview` before sending.

Where a posting is comes from three columns of `core.jobs`, judged when it is loaded
(`techjobradar/normalize/location.py`): `in_canada`, `in_ontario` and `remote`.

- Each one trusts a structured field first: Lever's country, Ashby's address country and
  region, and the workplace type.
- Then it reads the location texts, including Greenhouse's offices, which the stored
  `location` leaves out.
- A posting loaded before these columns existed has them empty. Alerts skip it until its
  board's next load.

## What "new" means

A posting is new until it has been sent: it is open, and `ops.alerts_sent` has no row for it.
"New" doesn't mean recently posted. So:

- the first run sends every posting that matches today (32 on 2026-11-30);
- later runs send the postings that appeared since, and any that start matching after you
  change the rules;
- a posting that closes and reopens is not sent again.

## Each posting once (CLAUDE.md rule 4)

Each Telegram message is sent in one transaction (`techjobradar/alerts/notify.py`):

```
BEGIN -> INSERT one ops.alerts_sent row per posting in the message -> send -> COMMIT
```

- **A send fails:** the transaction rolls back. The postings stay unsent, the run stops
  with "Needs a look" and exit code 1, and the next run sends them.
- **Two runs at once:** the second run's INSERT waits for the first transaction, then fails
  on the primary key (job_id, channel). It never sends the message a second time.
- **The one duplicate left:** exactly once is impossible with an outside service. If
  Telegram accepted a message but its answer was lost, or the process died before COMMIT,
  the next run sends that message again.
- **Why not commit first, then send:** that order would lose the alerts whenever Telegram is
  down. For a job search, a rare duplicate is the smaller harm.

## Messages

- Each message holds as many postings as fit in Telegram's limit of 4096 characters. Messages
  go out at most one per second, as the bot FAQ asks.
- Each posting shows its title, linked to the posting, then company, location and the date
  it was posted (UTC).
- Descriptions are never sent (CLAUDE.md rule 6).
- Newest posted first.

## Keeping the token secret

- The token lives only in `.env`, which is gitignored.
- The token is part of every Bot API URL, and httpx logs each request's URL at INFO, which
  our JSON logs record. So the Telegram code quiets the httpx logger during each call. It
  also keeps URLs out of error messages and keeps the token out of `repr`. Tests check that
  neither the alert log nor an error holds the token.
- Tests can't reach your chat: `tests/conftest.py` removes `TJR_TELEGRAM_*` for every test,
  although `make test` loads `.env`.

## Commands

| Command | What it does |
|---|---|
| `make alert` | Send the new matching postings; JSON log in `data/logs/alert-<run_id>.jsonl` |
| `make alert-preview` | Print what `make alert` would send; sends and records nothing |
| `make telegram-chat-id` | Show the chat id of everyone who messaged your bot lately |
| `make run` | Fetch, load, then alert. Alerts are skipped if `config/alerts.yaml` doesn't exist |

Exit codes of `make alert`:
- **0:** done.
- **1:** a message wasn't sent, for example because Telegram was down or refused the token.
  Its postings stay unsent, and the next run tries again.
- **2:** a Telegram setting is missing, or `config/alerts.yaml` has a mistake. Nothing was
  sent.

`make telegram-chat-id` exits with 1 if nobody has messaged the bot in the last 24 hours,
and with 2 if Telegram refuses the token.
