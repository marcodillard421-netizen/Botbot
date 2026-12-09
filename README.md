# CPM1 Change ID Fix (v11)

## What Was Updated
1. `cpm1_clone.py` (`web_bulk_clone`): Added out-of-memory (`MemoryError` / OOM) detection that sets a stop event, cancels pending tasks, runs garbage collection, caps default bulk concurrency safely, and returns `cancelled=True` with a clear cancellation message.
2. `main.py` (`api_bulk_clone`): Marks jobs with `status="cancelled"` when bulk clone is cancelled due to memory limits, prevents starting duplicate concurrent bulk clone jobs for the same user, and cleans up active job tracking.
3. `dashboard.html` (`resetProgressUI`, `pollJob`, `btnBulkClone`): Resets stale progress timers/fields before starting a new bulk clone, stops polling on `cancelled` status, and clearly labels `[CANCELLED]` states.

## Runtime configuration and security

The Render service starts `bot.py` (see `Procfile`). Configure these environment variables in Render:

- `BOT_TOKEN` — required for Telegram bot polling and Telegram Mini App signature verification. Use a newly regenerated token; do not reuse a token that was ever committed to Git.
- `ADMIN_IDS` — comma-separated Telegram numeric user IDs for administrators, for example `123456789,987654321`. There is no longer a built-in administrator list.
- `SECRET_KEY` — set a long random value for stable Flask signing across restarts. If omitted, a random key is generated at process start and existing signed sessions will not survive a restart.
- `SOURCE_EMAIL` and `SOURCE_PASSWORD` — optional credentials for the configured source-game account used by source-car copy actions. Leave unset if that feature is not used.

Runtime SQLite databases are created automatically and are intentionally excluded from Git. For persistent user/subscription/token data on Render, configure persistent storage or an external database; the local filesystem may be reset on redeploy.

## Safety notes

- API requests that act as a Telegram user must include valid Telegram-signed Mini App `initData`; a caller-supplied Telegram ID is not trusted.
- Rank updates only report API acceptance when the response contains an explicit positive result. This is not proof that the rank has appeared in-game.
- Custom bodykit editor data is not written during car cloning until its game protocol field mapping and encoding are verified. A clone containing that data stops before saving rather than silently dropping or corrupting it.
- Previously committed database files, tokens, and passwords may remain in Git history even after removal from the current branch. Rotate exposed bot/game-account credentials and consider purging sensitive historical commits before keeping the repository public.
