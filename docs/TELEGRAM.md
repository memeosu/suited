# Telegram Mini App setup

Private tables work in any browser. These steps also make them open inside Telegram, where
players are signed in with their Telegram account and can share invites in a chat. Chips are
free play money; the bot takes no payments.

## 1. Create the bot

1. In Telegram, open **@BotFather** and send `/newbot`.
2. Choose a display name and a username ending in `bot`.
3. BotFather replies with the **bot token**. It is a password for the bot: keep it out of the
   repository, chats and screenshots.

## 2. Create the Mini App

1. Send `/newapp` to BotFather and pick the bot.
2. Give a title, a short description and a 640×360 image.
3. When asked for the URL, enter `https://poker-equity-engine.vercel.app/tables`.
4. Choose a short name, for example `poker`. The Mini App link is then
   `https://t.me/<bot username>/<short name>`.

Optional: `/mybots` → the bot → **Bot Settings** → **Menu Button** → set the same URL, so the
bot's chat has a button that opens the tables.

## 3. Configure the services

| Where | Variable | Value |
|---|---|---|
| Render (API) → Environment | `TELEGRAM_BOT_TOKEN` | the token from step 1 |
| Vercel (web) → Settings → Environment Variables | `NEXT_PUBLIC_TELEGRAM_APP_URL` | `https://t.me/<bot username>/<short name>` |

Render restarts the API when the variable is saved. Vercel needs a new deployment, because
`NEXT_PUBLIC_` values are built into the page.

## How it works

- Telegram opens the page with signed init data. The page sends it to
  `POST /api/v1/players/telegram`. The API checks the signature with the bot token and the
  date (at most 24 hours old), then signs the player in under their Telegram first name.
- Invites are `https://t.me/<bot>/<app>?startapp=<code>`. Telegram passes the code to the
  page as `start_param`, and the page offers the seat.
- Without `TELEGRAM_BOT_TOKEN`, Telegram sign-in returns 503 and the page falls back to
  asking for a name. Without `NEXT_PUBLIC_TELEGRAM_APP_URL`, invites are normal web links.
