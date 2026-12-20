# Telegram Business message logger

Connect the bot in Telegram Business settings and send it `/menu` in your private chat.
The bot logs incoming messages in connected conversations. It skips your own messages.
The interface supports English, Ukrainian and Russian.

## Controls

| Command | What it opens |
| --- | --- |
| `/start`, `/menu`, `/status` | Connection status, edit highlighting and reply context |
| `/chats`, `/chat 123456` | Chat selection or settings for a specific private chat ID |
| `/stats` | Received messages, edits, deletions and media for today, 7 days, 30 days or all time |
| `/privacy`, `/storage` | Stored message count, exclusions, retention and clearing history |
| `/pause`, `/resume` | Stop or restart logging for all chats |
| `/retention` | Keep messages for 24 hours, 7, 30 or 90 days, or indefinitely |
| `/clear` | Ask for confirmation before clearing all history |

Edits and deletions trigger alerts by default. You can enable incoming message previews and
profile changes separately for each chat. Profile checks compare the sender's name, username
and accessible profile photo on incoming messages. The first check establishes the baseline.
Telegram may limit which photos the bot can see.

Sender names in alerts link to the sender’s Telegram username when available. Otherwise the bot
uses an [ID mention](https://core.telegram.org/bots/api#formatting-options), which Telegram may
restrict depending on the sender’s privacy settings and prior interactions with the bot.

Edit alerts strike out removals and bold additions. For small corrections within a word,
only the changed letters are highlighted. Context shows the original UTC timestamp,
elapsed time and a short preview of the message being replied to, when it is still stored in that
chat. Long alerts may be split into plain text. Statistics use UTC calendar days, start when the
upgrade is installed and count logged activity even when alerts are muted.

## Message formats

- Text, captions, photos, live photos, videos, GIFs, documents, audio, voice messages, stickers and video notes
- Rich messages with text comparisons on edits and native replay on deletion when possible.
  Buttons become text. If replay fails, the bot tries a text preview.
- Text summaries for checklists, polls, contacts, dice, games and story references

## Privacy and storage

Muting a chat leaves logging active. Excluding a chat stops logging and clears its saved messages,
profile and statistics after confirmation. Pausing skips incoming events, including edits and
deletions, until you resume. Skipped events cannot be recovered.

Retention defaults to indefinite. Shorter periods apply immediately on confirmation. The bot
also checks hourly for expired messages and inactive profiles, including while paused. Daily
statistics and chat settings survive expiration. Clearing history removes messages, profile
data and statistics, keeping chat IDs and preferences. It cannot remove alerts already sent to
Telegram. Disconnecting or replacing a connection clears the data for that connection.

Message content, media identifiers and profile snapshots are encrypted using the business
connection ID. Chat labels are encrypted using a key derived from the bot token. Chat IDs,
timestamps, reply IDs, message types, counts and preferences are stored as metadata.

## Upgrade and verification

The bot creates its settings and activity tables and adds missing message columns and indexes
on startup. The database user needs permission to create tables and indexes and alter tables.
Older messages without timestamps age from the upgrade date. Chats with known IDs appear
by ID until the next incoming message.

Keep the same database volume and business connection across upgrades. When a private message is
edited or deleted, the bot first checks the exact chat. For older rows without a chat ID, it uses
[Telegram’s account-wide private message IDs](https://core.telegram.org/api/updates) to find a
single matching row on that connection. Ambiguous matches are skipped. Clearing or excluding
a chat disables this recovery for that chat. Use `/clear` to remove all unassigned rows along
with the rest of the history. Previously missed deletion events cannot be replayed.

Docker builds compile the locales automatically. For a local checkout with the dependencies
installed, run `pybabel compile -d locales` before starting the bot. Run the tests with
`python -m unittest discover -s tests -v`. They use SQLite and mocked Telegram calls.
