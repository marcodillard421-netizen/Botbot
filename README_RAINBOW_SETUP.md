# cmp1 pickle tool — Rainbow Dashboard Setup Guide

## Where to Place `dashboard.html`
- Place `dashboard.html` in the **same project root folder** as `main_2.py` / `main_2_2.py` (alongside `login.html` / `login_3.html` and `miniapp.db`).
- Flask serves `/app` and `/dashboard` via `_html("dashboard.html")`, which checks `ROOT / "dashboard.html"` on disk first and falls back to `_DASH_B64` embedded inside the Python script if the file is missing.
- If you use a renamed file such as `dashboard_2.html`, either rename it to `dashboard.html` in the root folder or update `@flask_app.route("/app")` and `@flask_app.route("/dashboard")` to read that filename.

## Included Files in This Bundle
- `dashboard.html`: Rainbow-bordered Mini App dashboard UI with animated gradient borders (`.rb-card`, `.rb-btn`, `.rb-chip`, and `@keyframes rbShift`).
- `main_2.py`: Flask & Telegram bot launcher with `_DASH_B64` updated to match `dashboard.html`.
- `login_3.html`: Companion login page from the workspace.
- `README_RAINBOW_SETUP.md`: This setup and deployment reference.

## Quick Deployment Steps
1. Extract the zip archive into your project root directory (or overwrite `dashboard.html` and `main_2.py`).
2. Restart your Python / bot hosting process so Flask loads the updated file or `_DASH_B64`.
3. Open the Mini App from Telegram (**Open App**) and tap **↻ Sync** to refresh session details.
