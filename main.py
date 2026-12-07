import glob
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from flask import Flask, jsonify, request, send_from_directory

try:
    import telebot
except ImportError:
    telebot = None

# Wire CPM1 core & clone modules so `nuker` and helpers are available
nuker = None
try:
    import cpm1_core_2 as _cpm1_core
    import sys as _sys
    _sys.modules.setdefault("cpm1_core", _cpm1_core)
    nuker = getattr(_cpm1_core, "nuker", None)
    if nuker is None and hasattr(_cpm1_core, "SyncCPMNuker"):
        nuker = _cpm1_core.SyncCPMNuker()
        _cpm1_core.nuker = nuker
except Exception as _core_err:
    print(f"[WARN] Failed to load cpm1_core_2: {_core_err}")

try:
    import cpm1_2 as _cpm1_2
    import sys as _sys
    _sys.modules.setdefault("cpm1_clone", _cpm1_2)
    if nuker is None:
        nuker = getattr(_cpm1_2, "nuker", None)
except Exception as _clone_err:
    print(f"[WARN] Failed to load cpm1_2: {_clone_err}")

# ==============================================================================
# Configuration & Globals
# ==============================================================================

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
DB_PATH = os.environ.get("APP_DB_PATH", "app_data.sqlite3")
JOBS_DIR = os.environ.get("JOBS_DIR", "jobs_data")

ADMIN_IDS = {
    int(x.strip())
    for x in os.environ.get("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}
OWNER_IDS = {
    int(x.strip())
    for x in os.environ.get("OWNER_IDS", "").split(",")
    if x.strip().isdigit()
}

PLANS = {
    "1day": {"label": "1 Day Pass", "days": 1},
    "3day": {"label": "3 Day Pass", "days": 3},
    "10day": {"label": "10 Day Pass", "days": 10},
    "30day": {"label": "30 Day Pass", "days": 30},
    "lifetime": {"label": "Lifetime Pass", "days": 36500},
}

os.makedirs(JOBS_DIR, exist_ok=True)

flask_app = Flask(__name__, static_folder=".", static_url_path="")
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML") if (telebot and BOT_TOKEN) else None

_jobs = {}
_job_lock = threading.Lock()
_polling_started = False
_polling_lock = threading.Lock()


def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def is_admin(tg_id: int) -> bool:
    uid = int(tg_id or 0)
    return uid in ADMIN_IDS or uid in OWNER_IDS


def resolve_tg(body: dict):
    """Extract (tg_id, user_dict) from request payload or query params."""
    user = body.get("user") if isinstance(body.get("user"), dict) else {}
    raw_id = body.get("tg_id") or user.get("id") or request.args.get("tg_id")
    try:
        tg_id = int(raw_id) if raw_id is not None else 0
    except (ValueError, TypeError):
        tg_id = 0
    return (tg_id if tg_id > 0 else None), user


def upsert_user(tg_id: int, username: str = "", first_name: str = ""):
    now = time.time()
    with db() as c:
        c.execute(
            """INSERT INTO users (tg_id, username, first_name, sub_plan, sub_expires, joined_at, last_seen)
               VALUES (?, ?, ?, '', 0, ?, ?)
               ON CONFLICT(tg_id) DO UPDATE SET
                 username = COALESCE(NULLIF(excluded.username, ''), users.username),
                 first_name = COALESCE(NULLIF(excluded.first_name, ''), users.first_name),
                 last_seen = excluded.last_seen""",
            (int(tg_id), username or "", first_name or "", now, now),
        )
        c.commit()


# ==============================================================================
# Database Initialization & Promo Code Logic
# ==============================================================================

def init_promo_db():
    with db() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS promo_codes (
                code TEXT PRIMARY KEY,
                plan_key TEXT NOT NULL,
                max_uses INTEGER DEFAULT 1,
                used_count INTEGER DEFAULT 0,
                created_by INTEGER,
                created_at REAL DEFAULT 0,
                active INTEGER DEFAULT 1
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS promo_redemptions (
                code TEXT NOT NULL,
                tg_id INTEGER NOT NULL,
                redeemed_at REAL DEFAULT 0,
                PRIMARY KEY (code, tg_id)
            )"""
        )
        c.commit()


def init_db():
    with db() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                first_name TEXT DEFAULT '',
                sub_plan TEXT DEFAULT '',
                sub_expires REAL DEFAULT 0,
                joined_at REAL DEFAULT 0,
                last_seen REAL DEFAULT 0
            )"""
        )
        c.commit()
    init_promo_db()


def create_promo_code(code: str, plan_key: str, max_uses: int = 1, created_by: int = 0) -> tuple[bool, str]:
    clean = (code or "").strip().upper()
    if not clean or len(clean) < 3 or len(clean) > 32:
        return False, "Promo code must be 3-32 characters."
    if plan_key not in PLANS:
        return False, f"Invalid plan. Choose from: {', '.join(PLANS.keys())}"
    uses = max(1, int(max_uses or 1))
    with db() as c:
        c.execute(
            """INSERT OR REPLACE INTO promo_codes (code, plan_key, max_uses, used_count, created_by, created_at, active)
               VALUES (?, ?, ?, 0, ?, ?, 1)""",
            (clean, plan_key, uses, int(created_by or 0), time.time()),
        )
        c.commit()
    return True, f"Promo <code>{clean}</code> created ({PLANS[plan_key]['label']}, {uses} uses)."


def redeem_promo_code(tg_id: int, code: str) -> tuple[bool, str]:
    clean = (code or "").strip().upper()
    if not clean:
        return False, "Enter a promo code."
    uid = int(tg_id)
    now = time.time()
    with db() as c:
        row = c.execute("SELECT * FROM promo_codes WHERE code=?", (clean,)).fetchone()
        if not row or not row["active"]:
            return False, "Invalid or inactive promo code."
        if int(row["used_count"] or 0) >= int(row["max_uses"] or 1):
            return False, "Promo code has reached its usage limit."
        already = c.execute(
            "SELECT 1 FROM promo_redemptions WHERE code=? AND tg_id=?",
            (clean, uid),
        ).fetchone()
        if already:
            return False, "You have already redeemed this promo code."

        plan_key = row["plan_key"]
        plan = PLANS.get(plan_key)
        if not plan:
            return False, "Promo plan is no longer valid."

        user_row = c.execute("SELECT sub_expires FROM users WHERE tg_id=?", (uid,)).fetchone()
        base_ts = (
            float(user_row["sub_expires"])
            if (user_row and user_row["sub_expires"] and float(user_row["sub_expires"]) > now)
            else now
        )
        new_exp = base_ts + float(plan["days"]) * 86400

        c.execute(
            """INSERT INTO users (tg_id, sub_plan, sub_expires, joined_at, last_seen)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(tg_id) DO UPDATE SET
                 sub_plan = excluded.sub_plan,
                 sub_expires = excluded.sub_expires,
                 last_seen = excluded.last_seen""",
            (uid, plan_key, new_exp, now, now),
        )
        c.execute(
            "UPDATE promo_codes SET used_count = used_count + 1 WHERE code=?",
            (clean,),
        )
        c.execute(
            "INSERT INTO promo_redemptions (code, tg_id, redeemed_at) VALUES (?, ?, ?)",
            (clean, uid, now),
        )
        c.commit()

    exp_str = datetime.fromtimestamp(new_exp, tz=timezone.utc).strftime("%Y-%m-%d")
    return True, f"Redeemed <b>{clean}</b> - <b>{plan['label']}</b> active until {exp_str}."


# ==============================================================================
# Background Jobs Helpers
# ==============================================================================

def job_set(jid: str, patch: dict):
    now = time.time()
    with _job_lock:
        current = dict(_jobs.get(jid) or {"id": jid})
        current.update(patch)
        current["updated_at"] = now
        _jobs[jid] = current
        path = os.path.join(JOBS_DIR, f"{jid}.json")
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(current, fh)
        except OSError:
            pass


def job_get(jid: str):
    with _job_lock:
        if jid in _jobs:
            return dict(_jobs[jid])
        path = os.path.join(JOBS_DIR, f"{jid}.json")
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                _jobs[jid] = data
                return dict(data)
            except (OSError, ValueError):
                return None
        return None


def _load_all_jobs_from_disk():
    merged = {}
    for path in glob.glob(os.path.join(JOBS_DIR, "*.json")):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and data.get("id"):
                merged[data["id"]] = data
        except (OSError, ValueError):
            continue
    with _job_lock:
        merged.update(_jobs)
        _jobs.update(merged)
        return [dict(v) for v in _jobs.values()]


def start_job(jid: str, name: str, target, *args, **kwargs):
    job_set(jid, {
        "id": jid,
        "name": name,
        "status": "running",
        "percent": 0,
        "done": 0,
        "total": 0,
        "message": "Starting...",
    })

    def _runner():
        try:
            target(jid, *args, **kwargs)
            state = job_get(jid) or {}
            if state.get("status") == "running":
                job_set(jid, {"status": "completed", "percent": 100, "message": "Completed."})
        except Exception as exc:
            job_set(jid, {"status": "failed", "message": str(exc)})

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    return t


# ==============================================================================
# Flask Routes & API Endpoints
# ==============================================================================

@flask_app.route("/")
@flask_app.route("/dashboard_2.html")
def serve_dashboard():
    target_file = "dashboard_2.html" if os.path.exists("dashboard_2.html") else "dashboard.html"
    return send_from_directory(".", target_file)


@flask_app.route("/health")
def health():
    return jsonify({
        "ok": True,
        "bot_configured": bool(bot),
        "nuker_loaded": nuker is not None,
        "clothes_catalog_present": os.path.exists("clothes.json"),
    })


@flask_app.route("/api/redeem_promo", methods=["POST"])
def api_redeem_promo():
    body = request.get_json(silent=True) or {}
    tg_id, user = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
    upsert_user(tg_id, (user or {}).get("username") or "", (user or {}).get("first_name") or "")
    ok, msg = redeem_promo_code(tg_id, body.get("code") or "")
    return jsonify({"ok": ok, "message": msg if ok else None, "error": None if ok else msg})


@flask_app.route("/api/jobs")
def api_jobs():
    tg_id = request.args.get("tg_id", type=int)
    if not tg_id:
        return jsonify({"ok": False, "error": "tg_id_required"}), 400
    all_jobs = _load_all_jobs_from_disk()
    ordered = sorted(
        all_jobs,
        key=lambda j: float((j or {}).get("updated_at") or 0),
        reverse=True,
    )[:15]
    items = [
        {
            "id": j.get("id"),
            "name": j.get("name"),
            "status": j.get("status"),
            "percent": j.get("percent", 0),
            "done": j.get("done"),
            "total": j.get("total"),
            "message": j.get("message") or "",
        }
        for j in ordered
    ]
    return jsonify({"ok": True, "jobs": items})


@flask_app.route("/api/cpm_session")
def api_cpm_session():
    """Returns active CPM profile summary including garage car count when available."""
    tg_id = request.args.get("tg_id", type=int)
    if not tg_id:
        return jsonify({"ok": False, "error": "tg_id_required"}), 400

    if nuker is None:
        return jsonify({"ok": True, "profile": None})

    try:
        info = nuker.get_account_info(tg_id) or {}
        if not info.get("ok"):
            return jsonify({"ok": True, "profile": None})
        profile = {
            "name": info.get("name"),
            "money": info.get("money"),
            "coin": info.get("coin"),
            "player_id": info.get("localID"),
            "localID": info.get("localID"),
            "cars": info.get("cars", 0),
        }
        return jsonify({"ok": True, "profile": profile})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


# ==============================================================================
# Telegram Bot Commands & Polling Loop
# ==============================================================================

if bot:
    @bot.message_handler(commands=["start"])
    def cmd_start(message):
        u = message.from_user
        upsert_user(u.id, u.username or "", u.first_name or "")
        bot.reply_to(
            message,
            "Bot online. Use <code>/redeem CODE</code> to activate a promo code or open the dashboard.",
            parse_mode="HTML",
        )

    @bot.message_handler(commands=["makepromo"])
    def cmd_makepromo(message):
        if not is_admin(message.from_user.id):
            bot.reply_to(message, "Admin only.")
            return
        parts = (message.text or "").split()
        if len(parts) < 3:
            bot.reply_to(
                message,
                "Usage: <code>/makepromo CODE 1day|3day|10day|30day|lifetime [max_uses]</code>",
                parse_mode="HTML",
            )
            return
        code = parts[1]
        plan_key = parts[2].lower()
        max_uses = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 1
        ok, msg = create_promo_code(code, plan_key, max_uses=max_uses, created_by=message.from_user.id)
        bot.reply_to(message, ("✅ " if ok else "❌ ") + msg, parse_mode="HTML")

    @bot.message_handler(commands=["redeem"])
    def cmd_redeem(message):
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            bot.reply_to(message, "Usage: <code>/redeem YOUR_CODE</code>", parse_mode="HTML")
            return
        u = message.from_user
        upsert_user(u.id, u.username or "", u.first_name or "")
        ok, msg = redeem_promo_code(u.id, parts[1].strip())
        bot.reply_to(message, ("✅ " if ok else "❌ ") + msg, parse_mode="HTML")


def _run_bot_polling():
    if not bot:
        return
    try:
        bot.remove_webhook()
    except Exception:
        pass
    while True:
        try:
            bot.infinity_polling(non_stop=True, interval=1, timeout=30, skip_pending=False)
        except Exception as exc:
            print(f"[WARN] Telegram polling error: {exc}")
            time.sleep(5)


def ensure_bot_polling():
    global _polling_started
    if not bot:
        return
    with _polling_lock:
        if _polling_started:
            return
        _polling_started = True
        t = threading.Thread(target=_run_bot_polling, daemon=True)
        t.start()


init_db()
ensure_bot_polling()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    flask_app.run(host="0.0.0.0", port=port)
