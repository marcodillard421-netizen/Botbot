#!/usr/bin/env python3
"""cmp1 pickle tool — Mini App product (bot = launcher only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import pathlib
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl

import telebot
from telebot import types
from flask import Flask, jsonify, redirect, request

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
_ADMIN_RAW = [int(x) for x in os.environ.get("ADMIN_IDS", "8387050494").split(",") if x.strip()]
ADMIN_IDS = set(_ADMIN_RAW)
OWNER_ID = _ADMIN_RAW[0] if _ADMIN_RAW else None
WEBAPP_URL = (os.environ.get("WEBAPP_URL") or os.environ.get("PUBLIC_URL") or os.environ.get("APP_URL") or os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("RAILWAY_PUBLIC_DOMAIN") and ("https://"+os.environ["RAILWAY_PUBLIC_DOMAIN"]) or "").rstrip("/")
PORT = int(os.environ.get("SERVER_PORT") or os.environ.get("PORT") or "5000")

_DATA_DIR = os.environ.get("DATA_DIR") or next((d for d in ("/var/data","/data") if os.path.isdir(d) and os.access(d,os.W_OK)), "")
DB = os.environ.get("DB_PATH") or (str(pathlib.Path(_DATA_DIR)/"miniapp.db") if _DATA_DIR else str(ROOT / "miniapp.db"))
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML") if BOT_TOKEN else None

PLANS = {
    "1day": {
        "label": "1 Day",
        "days": 1,
        "price": "50 Stars / $1",
        "stars": 50,
    },
    "3day": {
        "label": "3 Days",
        "days": 3,
        "price": "120 Stars / $3",
        "stars": 120,
    },
    "10day": {
        "label": "10 Days",
        "days": 10,
        "price": "300 Stars / $6",
        "stars": 300,
    },
    "30day": {
        "label": "30 Days",
        "days": 30,
        "price": "500 Stars / $8",
        "stars": 500,
    },
    "lifetime": {
        "label": "Lifetime",
        "days": 36500,
        "price": "700 Stars / $12",
        "stars": 700,
    },
}

PAYMENTS_ENABLED = False
STARS_ENABLED = False
PAY_GCASH_NAME = ""
PAY_GCASH = ""
PAY_PAYPAL = ""
PAY_PAYPAL_ME = ""
PAY_VENMO = ""
PAY_OTHER = ""
PAY_NOTE = "Payments are currently disabled. Contact admin to be added by Telegram ID."


def _money_instructions():
    return "Payments are currently disabled. Contact admin to be added by Telegram ID."


def _money_instructions_plain():
    return "Payments disabled — contact admin by Telegram ID"


def money_pay_text(plan_key):
    plan = PLANS.get(plan_key) or {}
    return (
        "<b>Plan: %s</b>\n\n"
        "Payments are currently disabled.\n"
        "Contact admin with your Telegram ID to be added manually."
    ) % (plan.get("label", plan_key),)


_LOGIN_B64 = "PCFET0NUWVBFIGh0bWw+CjxodG1sIGxhbmc9ImVuIj4KPGhlYWQ+CjxtZXRhIGNoYXJzZXQ9InV0Zi04Ii8+CjxtZXRhIG5hbWU9InZpZXdwb3J0IiBjb250ZW50PSJ3aWR0aD1kZXZpY2Utd2lkdGgsIGluaXRpYWwtc2NhbGU9MSwgbWF4aW11bS1zY2FsZT0xLCB1c2VyLXNjYWxhYmxlPW5vIi8+Cjx0aXRsZT5jbXAxIHBpY2tsZSB0b29sIOKAlCBMb2dpbjwvdGl0bGU+CjxzY3JpcHQgc3JjPSJodHRwczovL3RlbGVncmFtLm9yZy9qcy90ZWxlZ3JhbS13ZWItYXBwLmpzIj48L3NjcmlwdD4KPHN0eWxlPgo6cm9vdCB7CiAgLS1iZzogIzA3MDkwZjsgLS1jYXJkOiAjMTAxNTIyOyAtLWNhcmQtMjogIzBiMGYxODsKICAtLWxpbmU6IHJnYmEoMjU1LDI1NSwyNTUsLjExKTsgLS10ZXh0OiAjZjFmNWZmOyAtLW11dGVkOiAjOTRhM2I4Owp9CiogeyBib3gtc2l6aW5nOiBib3JkZXItYm94OyBtYXJnaW46IDA7IHBhZGRpbmc6IDA7IH0KQGtleWZyYW1lcyByYlNoaWZ0IHsKICAwJSB7IGJhY2tncm91bmQtcG9zaXRpb246IDAlIDUwJTsgfQogIDUwJSB7IGJhY2tncm91bmQtcG9zaXRpb246IDEwMCUgNTAlOyB9CiAgMTAwJSB7IGJhY2tncm91bmQtcG9zaXRpb246IDAlIDUwJTsgfQp9CmJvZHkgewogIGZvbnQtZmFtaWx5OiAtYXBwbGUtc3lzdGVtLCBCbGlua01hY1N5c3RlbUZvbnQsICJTRiBQcm8gVGV4dCIsICJTZWdvZSBVSSIsIHN5c3RlbS11aSwgc2Fucy1zZXJpZjsKICBiYWNrZ3JvdW5kOgogICAgcmFkaWFsLWdyYWRpZW50KGNpcmNsZSBhdCAxNSUgMCUsIHJnYmEoMjU1LCA1OSwgNDgsIDAuMTYpLCB0cmFuc3BhcmVudCA0MiUpLAogICAgcmFkaWFsLWdyYWRpZW50KGNpcmNsZSBhdCA4NSUgMCUsIHJnYmEoMCwgMTk5LCAxOTAsIDAuMTYpLCB0cmFuc3BhcmVudCA0MiUpLAogICAgcmFkaWFsLWdyYWRpZW50KGNpcmNsZSBhdCA1MCUgMTAwJSwgcmdiYSgxNzUsIDgyLCAyMjIsIDAuMTQpLCB0cmFuc3BhcmVudCA0NiUpLAogICAgdmFyKC0tYmcpOwogIGNvbG9yOiB2YXIoLS10ZXh0KTsgbWluLWhlaWdodDogMTAwdmg7IHBhZGRpbmc6IDIwcHggMTZweDsKfQoud3JhcCB7IG1heC13aWR0aDogNDIwcHg7IG1hcmdpbjogMCBhdXRvOyBtaW4taGVpZ2h0OiA5MHZoOyBkaXNwbGF5OiBmbGV4OyBmbGV4LWRpcmVjdGlvbjogY29sdW1uOyBqdXN0aWZ5LWNvbnRlbnQ6IGNlbnRlcjsgfQouYnJhbmQgewogIHRleHQtYWxpZ246IGNlbnRlcjsgZm9udC13ZWlnaHQ6IDkwMDsgZm9udC1zaXplOiAxLjQ1cmVtOyBsZXR0ZXItc3BhY2luZzogMC4wMmVtOyBtYXJnaW4tYm90dG9tOiA2cHg7CiAgYmFja2dyb3VuZDogbGluZWFyLWdyYWRpZW50KDkwZGVnLCAjZmYzYjMwLCAjZmY5NTAwLCAjZmZjYzAwLCAjMzRjNzU5LCAjMDBjN2JlLCAjMDA3YWZmLCAjYWY1MmRlLCAjZmYyZDU1LCAjZmYzYjMwKTsKICBiYWNrZ3JvdW5kLXNpemU6IDI2MCUgMjYwJTsgYW5pbWF0aW9uOiByYlNoaWZ0IDVzIGxpbmVhciBpbmZpbml0ZTsKICAtd2Via2l0LWJhY2tncm91bmQtY2xpcDogdGV4dDsgYmFja2dyb3VuZC1jbGlwOiB0ZXh0OyBjb2xvcjogdHJhbnNwYXJlbnQ7Cn0KLnN1YiB7IHRleHQtYWxpZ246IGNlbnRlcjsgY29sb3I6IHZhcigtLW11dGVkKTsgZm9udC1zaXplOiAuODZyZW07IG1hcmdpbi1ib3R0b206IDIycHg7IH0KLmNhcmQgewogIHBvc2l0aW9uOiByZWxhdGl2ZTsgYmFja2dyb3VuZDogdmFyKC0tY2FyZCk7IGJvcmRlcjogMS41cHggc29saWQgdHJhbnNwYXJlbnQ7IGJvcmRlci1yYWRpdXM6IDE4cHg7CiAgcGFkZGluZzogMjBweCAxOHB4OyBiYWNrZ3JvdW5kLWNsaXA6IHBhZGRpbmctYm94OyBib3gtc2hhZG93OiAwIDEycHggMzJweCByZ2JhKDAsIDAsIDAsIDAuNDUpOwp9Ci5jYXJkOjpiZWZvcmUgewogIGNvbnRlbnQ6ICIiOyBwb3NpdGlvbjogYWJzb2x1dGU7IGluc2V0OiAtMS41cHg7IGJvcmRlci1yYWRpdXM6IGluaGVyaXQ7CiAgYmFja2dyb3VuZDogbGluZWFyLWdyYWRpZW50KDEyMGRlZywgI2ZmM2IzMCwgI2ZmOTUwMCwgI2ZmY2MwMCwgIzM0Yzc1OSwgIzAwYzdiZSwgIzAwN2FmZiwgI2FmNTJkZSwgI2ZmMmQ1NSwgI2ZmM2IzMCk7CiAgYmFja2dyb3VuZC1zaXplOiAzMjAlIDMyMCU7IGFuaW1hdGlvbjogcmJTaGlmdCA3cyBsaW5lYXIgaW5maW5pdGU7IHotaW5kZXg6IC0xOyBwb2ludGVyLWV2ZW50czogbm9uZTsKfQoudGFicyB7CiAgZGlzcGxheTogZmxleDsgYmFja2dyb3VuZDogdmFyKC0tY2FyZC0yKTsgYm9yZGVyOiAxcHggc29saWQgdmFyKC0tbGluZSk7CiAgYm9yZGVyLXJhZGl1czogOTk5cHg7IHBhZGRpbmc6IDRweDsgbWFyZ2luLWJvdHRvbTogMTZweDsgZ2FwOiA0cHg7Cn0KLnRhYiB7CiAgZmxleDogMTsgYm9yZGVyOiAwOyBiYWNrZ3JvdW5kOiB0cmFuc3BhcmVudDsgY29sb3I6IHZhcigtLW11dGVkKTsKICBmb250LXdlaWdodDogNzAwOyBmb250LXNpemU6IDAuOXJlbTsgcGFkZGluZzogMTBweDsgYm9yZGVyLXJhZGl1czogOTk5cHg7IGN1cnNvcjogcG9pbnRlcjsKICB0cmFuc2l0aW9uOiBjb2xvciAwLjE1cyBlYXNlOwp9Ci50YWIub24gewogIGJhY2tncm91bmQ6IGxpbmVhci1ncmFkaWVudCgxMjBkZWcsICNmZjNiMzAsICNmZjk1MDAsICNmZmNjMDAsICMzNGM3NTksICMwMDdhZmYsICNhZjUyZGUsICNmZjJkNTUpOwogIGJhY2tncm91bmQtc2l6ZTogMjgwJSAyODAlOyBhbmltYXRpb246IHJiU2hpZnQgNXMgbGluZWFyIGluZmluaXRlOwogIGNvbG9yOiAjZmZmOyB0ZXh0LXNoYWRvdzogMCAxcHggMnB4IHJnYmEoMCwwLDAsMC40NSk7Cn0KLmZpZWxkIHsgbWFyZ2luLWJvdHRvbTogMTJweDsgcG9zaXRpb246IHJlbGF0aXZlOyB9CmlucHV0IHsKICB3aWR0aDogMTAwJTsgYmFja2dyb3VuZDogdmFyKC0tY2FyZC0yKTsgYm9yZGVyOiAxcHggc29saWQgcmdiYSgyNTUsMjU1LDI1NSwwLjEyKTsKICBib3JkZXItcmFkaXVzOiAxMnB4OyBwYWRkaW5nOiAxNHB4IDE2cHg7IGNvbG9yOiB2YXIoLS10ZXh0KTsgZm9udC1zaXplOiAuOTVyZW07IG91dGxpbmU6IG5vbmU7CiAgdHJhbnNpdGlvbjogYm9yZGVyLWNvbG9yIDAuMTVzIGVhc2U7Cn0KaW5wdXQ6Zm9jdXMgeyBib3JkZXItY29sb3I6ICMzOGJkZjg7IH0KaW5wdXQ6OnBsYWNlaG9sZGVyIHsgY29sb3I6ICM2NDc0OGI7IH0KLnB3LXdyYXAgaW5wdXQgeyBwYWRkaW5nLXJpZ2h0OiA2NHB4OyB9Ci5wdy10b2dnbGUgewogIHBvc2l0aW9uOiBhYnNvbHV0ZTsgcmlnaHQ6IDEycHg7IHRvcDogNTAlOyB0cmFuc2Zvcm06IHRyYW5zbGF0ZVkoLTUwJSk7CiAgYmFja2dyb3VuZDogdHJhbnNwYXJlbnQ7IGJvcmRlcjogMDsgY29sb3I6ICNjYmQ1ZTE7IGZvbnQtc2l6ZTogMC44cmVtOyBmb250LXdlaWdodDogNzAwOwogIGN1cnNvcjogcG9pbnRlcjsgcGFkZGluZzogNHB4IDZweDsKfQouYnRuIHsKICB3aWR0aDogMTAwJTsgYm9yZGVyOiAwOyBib3JkZXItcmFkaXVzOiAxMnB4OyBwYWRkaW5nOiAxNHB4OyBtYXJnaW4tdG9wOiA2cHg7CiAgZm9udC13ZWlnaHQ6IDgwMDsgZm9udC1zaXplOiAwLjk1cmVtOyBsZXR0ZXItc3BhY2luZzogMC4wMmVtOyBjdXJzb3I6IHBvaW50ZXI7CiAgYmFja2dyb3VuZDogbGluZWFyLWdyYWRpZW50KDEyMGRlZywgI2ZmM2IzMCwgI2ZmOTUwMCwgI2ZmY2MwMCwgIzM0Yzc1OSwgIzAwYzdiZSwgIzAwN2FmZiwgI2FmNTJkZSwgI2ZmMmQ1NSwgI2ZmM2IzMCk7CiAgYmFja2dyb3VuZC1zaXplOiAzMDAlIDMwMCU7IGFuaW1hdGlvbjogcmJTaGlmdCA2cyBsaW5lYXIgaW5maW5pdGU7CiAgY29sb3I6ICNmZmY7IHRleHQtc2hhZG93OiAwIDFweCAycHggcmdiYSgwLDAsMCwwLjQ1KTsKICBib3gtc2hhZG93OiAwIDZweCAyMHB4IHJnYmEoMCwgMTIyLCAyNTUsIDAuMjIpOyB0cmFuc2l0aW9uOiB0cmFuc2Zvcm0gMC4xMnMgZWFzZTsKfQouYnRuOmFjdGl2ZSB7IHRyYW5zZm9ybTogc2NhbGUoMC45OSk7IH0KLmVyciB7IGNvbG9yOiAjZmY5NTAwOyBmb250LXNpemU6IC44M3JlbTsgdGV4dC1hbGlnbjogY2VudGVyOyBtYXJnaW4tdG9wOiAxMnB4OyBtaW4taGVpZ2h0OiAxLjJlbTsgfQouZm9vdCB7CiAgdGV4dC1hbGlnbjogY2VudGVyOyBjb2xvcjogdmFyKC0tbXV0ZWQpOyBmb250LXNpemU6IDAuNzhyZW07IG1hcmdpbi10b3A6IDE2cHg7Cn0KLmZvb3QgYSB7CiAgZm9udC13ZWlnaHQ6IDcwMDsgdGV4dC1kZWNvcmF0aW9uOiBub25lOyBjdXJzb3I6IHBvaW50ZXI7CiAgYmFja2dyb3VuZDogbGluZWFyLWdyYWRpZW50KDkwZGVnLCAjZmY5NTAwLCAjZmZjYzAwLCAjMzRjNzU5LCAjMDBjN2JlLCAjMDA3YWZmLCAjYWY1MmRlKTsKICBiYWNrZ3JvdW5kLXNpemU6IDI0MCUgMjQwJTsgYW5pbWF0aW9uOiByYlNoaWZ0IDZzIGxpbmVhciBpbmZpbml0ZTsKICAtd2Via2l0LWJhY2tncm91bmQtY2xpcDogdGV4dDsgYmFja2dyb3VuZC1jbGlwOiB0ZXh0OyBjb2xvcjogdHJhbnNwYXJlbnQ7Cn0KPC9zdHlsZT4KPC9oZWFkPgo8Ym9keT4KPGRpdiBjbGFzcz0id3JhcCI+CiAgPGRpdiBjbGFzcz0iYnJhbmQiPmNtcDEgcGlja2xlIHRvb2w8L2Rpdj4KICA8ZGl2IGNsYXNzPSJzdWIiPlNpZ24gaW4gd2l0aCB5b3VyIENQTTEgYWNjb3VudDwvZGl2PgogIDxkaXYgY2xhc3M9ImNhcmQiPgogICAgPGRpdiBjbGFzcz0idGFicyI+CiAgICAgIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0idGFiIG9uIiBpZD0idGFiTCI+TG9naW48L2J1dHRvbj4KICAgICAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJ0YWIiIGlkPSJ0YWJSIj5SZWdpc3RlcjwvYnV0dG9uPgogICAgPC9kaXY+CiAgICA8Zm9ybSBpZD0iZm9ybSI+CiAgICAgIDxkaXYgY2xhc3M9ImZpZWxkIj48aW5wdXQgdHlwZT0iZW1haWwiIGlkPSJlbWFpbCIgcGxhY2Vob2xkZXI9IkVtYWlsIiByZXF1aXJlZC8+PC9kaXY+CiAgICAgIDxkaXYgY2xhc3M9ImZpZWxkIHB3LXdyYXAiPgogICAgICAgIDxpbnB1dCB0eXBlPSJwYXNzd29yZCIgaWQ9InBhc3MiIHBsYWNlaG9sZGVyPSJQYXNzd29yZCIgcmVxdWlyZWQvPgogICAgICAgIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0icHctdG9nZ2xlIiBpZD0icHdUb2dnbGUiPlNob3c8L2J1dHRvbj4KICAgICAgPC9kaXY+CiAgICAgIDxidXR0b24gdHlwZT0ic3VibWl0IiBjbGFzcz0iYnRuIiBpZD0iZ28iPkxvZ2luPC9idXR0b24+CiAgICAgIDxkaXYgY2xhc3M9ImVyciIgaWQ9ImVyciI+PC9kaXY+CiAgICA8L2Zvcm0+CiAgPC9kaXY+CiAgPGRpdiBjbGFzcz0iZm9vdCI+T3BlbiB0aGlzIE1pbmkgQXBwIGZyb20gdGhlIFRlbGVncmFtIGJvdCDCtyA8YSBpZD0ib3BlbkFwcExpbmsiIGhyZWY9Ii9hcHAiPk9wZW4gQXBwPC9hPjwvZGl2Pgo8L2Rpdj4KPHNjcmlwdD4KY29uc3QgdGcgPSB3aW5kb3cuVGVsZWdyYW0gJiYgd2luZG93LlRlbGVncmFtLldlYkFwcDsKaWYgKHRnKSB7CiAgdHJ5IHsKICAgIHRnLnJlYWR5KCk7IHRnLmV4cGFuZCgpOwogICAgdGcuc2V0SGVhZGVyQ29sb3IoJyMwNzA5MGYnKTsKICAgIHRnLnNldEJhY2tncm91bmRDb2xvcignIzA3MDkwZicpOwogIH0gY2F0Y2goZSl7fQp9CmxldCBtb2RlID0gJ2xvZ2luJzsKZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3RhYkwnKS5vbmNsaWNrID0gKCkgPT4gewogIG1vZGUgPSAnbG9naW4nOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0YWJMJykuY2xhc3NMaXN0LmFkZCgnb24nKTsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgndGFiUicpLmNsYXNzTGlzdC5yZW1vdmUoJ29uJyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2dvJykudGV4dENvbnRlbnQgPSAnTG9naW4nOwp9Owpkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgndGFiUicpLm9uY2xpY2sgPSAoKSA9PiB7CiAgbW9kZSA9ICdyZWdpc3Rlcic7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3RhYlInKS5jbGFzc0xpc3QuYWRkKCdvbicpOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0YWJMJykuY2xhc3NMaXN0LnJlbW92ZSgnb24nKTsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZ28nKS50ZXh0Q29udGVudCA9ICdSZWdpc3Rlcic7Cn07CmRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdwd1RvZ2dsZScpLm9uY2xpY2sgPSAoKSA9PiB7CiAgY29uc3QgaW5wID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3Bhc3MnKTsKICBjb25zdCBidG4gPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgncHdUb2dnbGUnKTsKICBpZiAoaW5wLnR5cGUgPT09ICdwYXNzd29yZCcpIHsgaW5wLnR5cGUgPSAndGV4dCc7IGJ0bi50ZXh0Q29udGVudCA9ICdIaWRlJzsgfQogIGVsc2UgeyBpbnAudHlwZSA9ICdwYXNzd29yZCc7IGJ0bi50ZXh0Q29udGVudCA9ICdTaG93JzsgfQp9OwpmdW5jdGlvbiB0Z1VzZXIoKSB7CiAgY29uc3QgaW5pdERhdGEgPSAodGcgJiYgdGcuaW5pdERhdGEpIHx8ICcnOwogIGxldCB0Z19pZCA9IG51bGwsIHVzZXJuYW1lID0gJycsIGZpcnN0X25hbWUgPSAnJywgbGFzdF9uYW1lID0gJyc7CiAgaWYgKHRnICYmIHRnLmluaXREYXRhVW5zYWZlICYmIHRnLmluaXREYXRhVW5zYWZlLnVzZXIpIHsKICAgIGNvbnN0IHUgPSB0Zy5pbml0RGF0YVVuc2FmZS51c2VyOwogICAgdGdfaWQgPSB1LmlkOyB1c2VybmFtZSA9IHUudXNlcm5hbWUgfHwgJyc7IGZpcnN0X25hbWUgPSB1LmZpcnN0X25hbWUgfHwgJyc7IGxhc3RfbmFtZSA9IHUubGFzdF9uYW1lIHx8ICcnOwogIH0KICByZXR1cm4geyBpbml0RGF0YSwgdGdfaWQsIHVzZXJuYW1lLCBmaXJzdF9uYW1lLCBsYXN0X25hbWUgfTsKfQpkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZm9ybScpLm9uc3VibWl0ID0gYXN5bmMgKGUpID0+IHsKICBlLnByZXZlbnREZWZhdWx0KCk7CiAgY29uc3QgZXJyID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2VycicpOwogIGNvbnN0IGVtYWlsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2VtYWlsJykudmFsdWUudHJpbSgpOwogIGNvbnN0IHBhc3N3b3JkID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3Bhc3MnKS52YWx1ZTsKICBjb25zdCB1ID0gdGdVc2VyKCk7CiAgaWYgKCF1LmluaXREYXRhICYmICF1LnRnX2lkKSB7IGVyci50ZXh0Q29udGVudCA9ICdPcGVuIGZyb20gVGVsZWdyYW0gYm90IOKGkiBPcGVuIEFwcCc7IHJldHVybjsgfQogIGVyci50ZXh0Q29udGVudCA9IG1vZGUgPT09ICdsb2dpbicgPyAnU2lnbmluZyBpbuKApicgOiAnQ3JlYXRpbmcgYWNjb3VudOKApic7CiAgdHJ5IHsKICAgIGNvbnN0IHJlcyA9IGF3YWl0IGZldGNoKG1vZGUgPT09ICdsb2dpbicgPyAnL2FwaS9jcG1fbG9naW4nIDogJy9hcGkvY3BtX3JlZ2lzdGVyJywgewogICAgICBtZXRob2Q6ICdQT1NUJywgaGVhZGVyczogeyAnQ29udGVudC1UeXBlJzogJ2FwcGxpY2F0aW9uL2pzb24nIH0sCiAgICAgIGJvZHk6IEpTT04uc3RyaW5naWZ5KHsgZW1haWwsIHBhc3N3b3JkLCAuLi51IH0pCiAgICB9KTsKICAgIGNvbnN0IGRhdGEgPSBhd2FpdCByZXMuanNvbigpOwogICAgaWYgKGRhdGEub2spIGxvY2F0aW9uLmhyZWYgPSAnL2FwcCc7CiAgICBlbHNlIGVyci50ZXh0Q29udGVudCA9IGRhdGEuZXJyb3IgfHwgZGF0YS5tZXNzYWdlIHx8ICdGYWlsZWQnOwogIH0gY2F0Y2ggKGV4KSB7IGVyci50ZXh0Q29udGVudCA9IFN0cmluZyhleCk7IH0KfTsKPC9zY3JpcHQ+CjwvYm9keT4KPC9odG1sPgo="""
_DASH_B64 = ""


# Design sources kept in code file so host restart/reset cannot erase them.
# Add one per line: "Name | Category | Description | email | password",
DESIGN_SOURCES = [
]

def db():
    c = sqlite3.connect(DB, check_same_thread=False, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with db() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, last_name TEXT,
                photo_url TEXT, sub_plan TEXT, sub_expires REAL, joined_at REAL, last_seen REAL)"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT)"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS sub_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER, username TEXT,
                plan TEXT, status TEXT DEFAULT 'pending', created_at REAL,
                decided_by INTEGER, granted_days INTEGER)"""
        )
        c.execute("""CREATE TABLE IF NOT EXISTS promo_codes (code TEXT PRIMARY KEY, days INTEGER, max_uses INTEGER DEFAULT 0, uses INTEGER DEFAULT 0, active INTEGER DEFAULT 1, created_by INTEGER, created_at REAL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS promo_redemptions (code TEXT, tg_id INTEGER, redeemed_at REAL, PRIMARY KEY(code,tg_id))""")
        c.execute("""CREATE TABLE IF NOT EXISTS design_sources (id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT,category TEXT,description TEXT,email TEXT,password TEXT,active INTEGER DEFAULT 1,created_at REAL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS map_presets (preset TEXT PRIMARY KEY,email TEXT NOT NULL,password TEXT NOT NULL,updated_at REAL)""")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY,owner INTEGER,count INTEGER,source TEXT,status TEXT,created_at REAL)")
        c.execute("CREATE TABLE IF NOT EXISTS car_ids (id INTEGER PRIMARY KEY,name TEXT,company TEXT,type TEXT,region TEXT)")
        for row in [(0, 'BMW M3 E36', 'BMW', 'Sports Sedan', 'Europe'), (1, 'BMW 135i', 'BMW', 'Hatchback', 'Europe'), (2, 'Volkswagen Scirocco', 'Volkswagen', 'Coupe', 'Europe'), (3, 'BMW M5 F10', 'BMW', 'Sports Sedan', 'Europe'), (4, 'Mercedes G63', 'Mercedes-Benz', 'SUV', 'Europe'), (5, 'Chevrolet Camaro', 'Chevrolet', 'Muscle Car', 'North America'), (6, 'Subaru BRZ', 'Subaru', 'Sports Coupe', 'Asia'), (7, 'Lexus LFA', 'Lexus', 'Supercar', 'Asia'), (8, 'Infinity G37', 'Infiniti', 'Coupe', 'Asia'), (9, 'Subaru Impreza WRX STI', 'Subaru', 'Sports Sedan', 'Asia'), (10, 'Ferrari F12 Berlinetta', 'Ferrari', 'Supercar', 'Europe'), (11, 'Nissan Skyline R34', 'Nissan', 'Sports Coupe', 'Asia'), (12, 'Mitsubishi Evo X v3', 'Mitsubishi', 'Sports Sedan', 'Asia'), (13, 'Honda Civic Redesign', 'Honda', 'Sedan', 'Asia'), (14, 'Nissan GTR R35', 'Nissan', 'Supercar', 'Asia'), (15, 'Audi RS6 C7 v3', 'Audi', 'Wagon', 'Europe'), (17, 'Mercedes C63 AMG C204', 'Mercedes-Benz', 'Coupe', 'Europe'), (18, 'Lamborghini Huracan', 'Lamborghini', 'Supercar', 'Europe'), (19, 'Mercedes AMG GT', 'Mercedes-Benz', 'Sports Car', 'Europe'), (20, 'Audi TTRS', 'Audi', 'Coupe', 'Europe'), (21, 'Jeep Wrangler', 'Jeep', 'Off-road', 'North America'), (22, 'BMW M6 F12', 'BMW', 'Sports Sedan', 'Europe'), (23, 'Hyundai Veloster', 'Hyundai', 'Hatchback', 'Asia'), (24, 'Porsche Panamera Turbo S', 'Porsche', 'Sedan', 'Europe'), (27, 'Bugatti Chiron v3', 'Bugatti', 'Hypercar', 'Europe'), (28, 'Porsche Cayenne Turbo S', 'Porsche', 'SUV', 'Europe'), (29, 'Honda Civic', 'Honda', 'Sedan', 'Asia'), (30, 'BMW M5 E39', 'BMW', 'Sports Sedan', 'Europe'), (31, 'BMW M3 E60', 'BMW', 'Sports Sedan', 'Europe'), (32, 'Koenigsegg Agera R', 'Koenigsegg', 'Hypercar', 'Europe'), (35, 'Ford Mustang Boss 302', 'Ford', 'Muscle Car', 'North America'), (37, 'Ford Transit', 'Ford', 'Van', 'North America'), (39, 'Dodge Charger', 'Dodge', 'Sedan', 'North America'), (40, 'Chevrolet Corvette ZR1 C7', 'Chevrolet', 'Sports Car', 'North America'), (41, 'McLaren P1', 'McLaren', 'Hypercar', 'Europe'), (43, 'Lexus GS350', 'Lexus', 'Sedan', 'Asia'), (44, 'Lamborghini Veneno', 'Lamborghini', 'Hypercar', 'Europe'), (45, 'BMW E34 540i', 'BMW', 'Sedan', 'Europe'), (47, 'Honda S2000', 'Honda', 'Roadster', 'Asia'), (48, 'Mazda RX8', 'Mazda', 'Sports Coupe', 'Asia'), (49, 'Toyota Supra A80', 'Toyota', 'Sports Coupe', 'Asia'), (51, 'Ferrari 250 GT California', 'Ferrari', 'Classic', 'Europe'), (53, 'Nissan Skyline 2000GTR', 'Nissan', 'Classic', 'Asia'), (54, 'BMW M535i E28', 'BMW', 'Sedan', 'Europe'), (55, 'Hummer H1', 'Hummer', 'SUV', 'North America'), (56, 'BMW M3 E92', 'BMW', 'Sports Coupe', 'Europe'), (57, 'Cadillac CTV', 'Cadillac', 'Sedan', 'North America'), (58, 'Ferrari 458 Italia', 'Ferrari', 'Supercar', 'Europe'), (59, 'Smart Fortwo', 'Smart', 'City Car', 'Europe'), (60, 'Cadillac Escalade', 'Cadillac', 'SUV', 'North America'), (61, 'Mercedes W221 AMG S65', 'Mercedes-Benz', 'Sedan', 'Europe'), (62, 'Dodge Charger SRT', 'Dodge', 'Sedan', 'North America'), (65, 'Lamborghini Gallardo Spyder', 'Lamborghini', 'Supercar', 'Europe'), (66, 'Chrysler 300', 'Chrysler', 'Sedan', 'North America'), (70, 'Scania R730', 'Scania', 'Truck', 'Europe'), (74, 'Peugeot 308', 'Peugeot', 'Hatchback', 'Europe'), (76, 'BMW Z4 E89', 'BMW', 'Roadster', 'Europe'), (77, 'Mini Cooper', 'Mini', 'Hatchback', 'Europe'), (82, 'Mitsubishi Evo 9', 'Mitsubishi', 'Sports Sedan', 'Asia'), (85, 'Ford F150 Raptor', 'Ford', 'Pickup', 'North America'), (86, 'BMW X5M E73', 'BMW', 'SUV', 'Europe'), (87, 'Mercedes CL65', 'Mercedes-Benz', 'Coupe', 'Europe'), (88, 'BMW M3 E46', 'BMW', 'Sports Coupe', 'Europe'), (89, 'Hudson Hornet', 'Hudson', 'Classic', 'North America'), (99, 'LADA Priora', 'Lada', 'Sedan', 'Europe'), (100, 'Tofas Sahin', 'Tofaş', 'Sedan', 'Asia'), (102, 'LADA 2114', 'Lada', 'Hatchback', 'Europe'), (103, 'BMW M4 F82', 'BMW', 'Sports Coupe', 'Europe'), (104, 'BMW M5 F90', 'BMW', 'Sports Sedan', 'Europe'), (105, 'Dodge Challenger Hellcat', 'Dodge', 'Muscle Car', 'North America'), (106, 'Mercedes 190Evo', 'Mercedes-Benz', 'Sedan', 'Europe'), (107, 'Audi R8 v3', 'Audi', 'Supercar', 'Europe'), (108, 'Audi Quattro', 'Audi', 'Coupe', 'Europe'), (109, 'Porsche 911 991', 'Porsche', 'Sports Car', 'Europe'), (110, 'Land Rover Range Rover Sport', 'Land Rover', 'SUV', 'Europe'), (111, 'Acura NSX', 'Acura', 'Supercar', 'Asia'), (112, 'Mercedes S600 W140', 'Mercedes-Benz', 'Sedan', 'Europe'), (113, 'Volkswagen Mk7 TSI', 'Volkswagen', 'Hatchback', 'Europe'), (114, 'Mercedes W213 AMG E63', 'Mercedes-Benz', 'Sedan', 'Europe'), (116, 'Mustang GT500', 'Ford', 'Muscle Car', 'North America'), (117, 'Audi RS5', 'Audi', 'Coupe', 'Europe'), (118, 'BMW X6M F86', 'BMW', 'SUV', 'Europe'), (120, 'Toyota Camry 0', 'Toyota', 'Sedan', 'Asia'), (121, 'Toyota Land Cruiser 200', 'Toyota', 'SUV', 'Asia'), (123, 'Mercedes GLE 63S', 'Mercedes-Benz', 'SUV', 'Europe'), (124, 'Rolls Royce Dawn', 'Rolls-Royce', 'Convertible', 'Europe'), (125, 'Lamborghini Urus', 'Lamborghini', 'SUV', 'Europe'), (126, 'GMC Sierra Double Cab', 'GMC', 'Pickup', 'North America'), (127, 'BMW M2 F87', 'BMW', 'Coupe', 'Europe'), (128, 'Nissan Silvia S15', 'Nissan', 'Sports Coupe', 'Asia'), (129, 'Mazda RX7', 'Mazda', 'Sports Coupe', 'Asia'), (130, 'Ford GT', 'Ford', 'Supercar', 'North America'), (132, 'LADA 2107', 'Lada', 'Sedan', 'Europe'), (133, 'Perodua Mywi', 'Perodua', 'Hatchback', 'Asia'), (134, 'Toyota Mark2', 'Toyota', 'Sedan', 'Asia'), (135, 'Audi RS6 C8', 'Audi', 'Wagon', 'Europe'), (136, 'Mercedes W222 S63', 'Mercedes-Benz', 'Sedan', 'Europe'), (138, 'BMW i8', 'BMW', 'Plug-in Hybrid', 'Europe'), (139, 'Ford Crown Victoria', 'Ford', 'Sedan', 'North America'), (140, 'Toyota AE86 Trueno', 'Toyota', 'Coupe', 'Asia'), (141, 'Dodge Viper ACR', 'Dodge', 'Sports Car', 'North America'), (142, 'Mercedes GT63s', 'Mercedes-Benz', 'Sedan', 'Europe'), (143, 'Mercedes G63 W463', 'Mercedes-Benz', 'SUV', 'Europe'), (144, 'BMW M8 F92', 'BMW', 'Sports Sedan', 'Europe'), (145, 'Nissan 350Z', 'Nissan', 'Sports Coupe', 'Asia'), (146, 'LADA Niva', 'Lada', 'SUV', 'Europe'), (147, 'Honda Civic TypeR FK2', 'Honda', 'Hatchback', 'Asia'), (148, 'Ford Mustang', 'Ford', 'Muscle Car', 'North America'), (149, 'Chevrolet Bel Air', 'Chevrolet', 'Classic', 'North America'), (150, 'Toyota Supra A90', 'Toyota', 'Sports Coupe', 'Asia'), (152, 'Tofas Sahin', 'Tofaş', 'Sedan', 'Asia'), (153, 'BMW M4 G82', 'BMW', 'Coupe', 'Europe'), (154, 'Toyota Hilux GLX AN120', 'Toyota', 'Pickup', 'Asia'), (155, 'F1 (Red)', 'Formula One', 'Race Car', 'Europe'), (156, 'Nissan Skyline R34', 'Nissan', 'Sports Coupe', 'Asia'), (157, 'Volkswagen Golf Mk2 GTI', 'Volkswagen', 'Hatchback', 'Europe'), (158, 'Mazda Miata MX5 2016', 'Mazda', 'Roadster', 'Asia'), (159, 'Lamborghini Aventador SVJ', 'Lamborghini', 'Supercar', 'Europe'), (160, 'Dodge Challenger', 'Dodge', 'Muscle Car', 'North America'), (161, 'Jeep Grand Cherokee', 'Jeep', 'SUV', 'North America'), (162, 'McLaren 720s Senna', 'McLaren', 'Supercar', 'Europe'), (163, 'Mercedes W113 SL', 'Mercedes-Benz', 'Classic', 'Europe'), (164, 'Nomad Buggy', 'Nomad', 'Off-road', 'North America'), (165, 'F1 Ferrari SF90 (Blue)', 'Ferrari', 'Race Car', 'Europe'), (166, 'Chevrolet Corvette C8', 'Chevrolet', 'Sports Car', 'North America'), (167, 'Dodge Ram TRX', 'Dodge', 'Pickup', 'North America'), (168, 'Ford Explorer', 'Ford', 'SUV', 'North America'), (169, 'Bentley Continental GT', 'Bentley', 'Coupe', 'Europe'), (170, 'Peterbilt 579', 'Peterbilt', 'Truck', 'North America'), (171, 'DAF XG480', 'DAF', 'Truck', 'Europe'), (172, 'Rolls Royce Cullinan', 'Rolls-Royce', 'SUV', 'Europe'), (173, 'Mercedes CLS63 v4', 'Mercedes-Benz', 'Sedan', 'Europe'), (175, 'Mercedes W210 AMG E55', 'Mercedes-Benz', 'Sedan', 'Europe'), (179, 'Dodge Diplomat', 'Dodge', 'Sedan', 'North America'), (180, 'Ford F150', 'Ford', 'Pickup', 'North America'), (181, 'Ford Mustang 65', 'Ford', 'Classic', 'North America'), (182, 'Ford F150 Ken Block', 'Ford', 'Pickup', 'North America'), (183, 'Ford Mustang KenBlock', 'Ford', 'Muscle Car', 'North America'), (184, 'Mitsubishi Eclipse', 'Mitsubishi', 'Coupe', 'Asia'), (185, 'Chevrolet Impala', 'Chevrolet', 'Sedan', 'North America'), (186, 'Chevrolet Astro', 'Chevrolet', 'Van', 'North America'), (187, 'Mazda Miata MX5 1994', 'Mazda', 'Roadster', 'Asia'), (188, 'Porsche GT3 RS', 'Porsche', 'Sports Car', 'Europe'), (190, 'Peugeot 406', 'Peugeot', 'Sedan', 'Europe'), (191, 'Public Bus', 'Generic', 'Bus', 'Europe'), (192, 'Dodge Ram TRX', 'Dodge', 'Offroad', 'USA'), (194, 'Mercedes McLaren SLR', 'Mercedes-Benz', 'Supercar', 'Europe'), (195, 'Intercity Bus', 'Generic', 'Bus', 'Europe'), (196, 'Ford Falcon', 'Ford', 'Sedan', 'Australia'), (197, 'Volkswagen Type2', 'Volkswagen', 'Van', 'Europe'), (198, 'Koenigsegg Jesko', 'Koenigsegg', 'Hypercar', 'Europe'), (199, 'Chevrolet Corvette C6', 'Chevrolet', 'Sports Car', 'North America'), (200, 'Dodge Durango', 'Dodge', 'SUV', 'North America'), (201, 'Mercedes CLK GTR', 'Mercedes-Benz', 'Supercar', 'Europe'), (202, 'Pagani Zonda', 'Pagani', 'Hypercar', 'Europe'), (204, 'Mercedes Sprinter', 'Mercedes-Benz', 'Van', 'Europe'), (205, 'Porsche 911', 'Porsche', 'Sports Car', 'Europe'), (206, 'Alfa Romeo Giulia', 'Alfa Romeo', 'Sedan', 'Europe'), (207, 'Porsche 919', 'Porsche', 'Race Car', 'Europe'), (208, 'Ford Bronco', 'Ford', 'SUV', 'North America'), (209, 'Lexus ISF', 'Lexus', 'Sedan', 'Asia'), (210, 'Corvette ZR1 C3', 'Chevrolet', 'Sports Car', 'North America'), (211, 'Audi RS7', 'Audi', 'Sedan', 'Europe'), (215, 'Chevrolet Tahoe', 'Chevrolet', 'SUV', 'North America'), (217, 'BMW X7', 'BMW', 'SUV', 'Europe'), (218, 'Toyota Crown Athlete G', 'Toyota', 'Sedan', 'Asia'), (219, 'Volkswagen Passat B8 R-Line', 'Volkswagen', 'Sedan', 'Europe'), (220, 'Nissan 240Z S30', 'Nissan', 'Classic', 'Asia'), (221, 'Honda NSX 1990', 'Honda', 'Sports Car', 'Asia'), (222, 'Porsche 918 Spyder', 'Porsche', 'Hypercar', 'Europe'), (223, 'DeLorean DMC', 'DeLorean', 'Classic', 'North America'), (224, 'Subaru WRX STI 2018', 'Subaru', 'Sedan', 'Asia'), (226, 'Fiat Doblo', 'Fiat', 'Van', 'Europe'), (227, 'Mercedes AMG One', 'Mercedes-Benz', 'Hypercar', 'Europe'), (228, 'Audi RS2 v6', 'Audi', 'Wagon', 'Europe'), (229, 'Ferrari F40', 'Ferrari', 'Supercar', 'Europe'), (230, 'Land Rover Defender', 'Land Rover', 'SUV', 'Europe'), (231, 'Toyota Land Cruiser 80', 'Toyota', 'SUV', 'Asia'), (232, 'Kia Stinger', 'Kia', 'Sedan', 'Asia'), (233, 'BMW 760i 2024', 'BMW', 'Sedan', 'Europe'), (234, 'Aston Martin2 Vantage', 'Aston Martin', 'Sports Car', 'Europe'), (235, 'Ford Mustang 2024 v7', 'Ford', 'Muscle Car', 'North America'), (236, 'Fleetwood Bounder 1986', 'Fleetwood', 'RV', 'North America'), (238, 'BMW M5 G90', 'BMW', 'Sports Sedan', 'North America'), (239, 'Cadillac Escalade', 'Cadillac', 'SUV', 'North America'), (240, 'Ford Focus RS mk2 v4', 'Ford', 'Hatchback', 'Europe'), (241, 'Ferrari LaFerrari', 'Ferrari', 'Hypercar', 'Europe'), (242, 'Chevrolet Camaro SS 2018', 'Chevrolet', 'Muscle Car', 'North America'), (243, 'Jeep Rubicon Gladiator', 'Jeep', 'Pickup', 'North America'), (244, 'Range Rover 2025', 'Land Rover', 'SUV', 'Europe'), (245, 'Toyota Yaris GR', 'Toyota', 'Hatchback', 'Asia'), (248, 'Skoda Superb Combi 2023', 'Škoda', 'Wagon', 'Europe'), (249, 'Mercedes-Maybach S-Class (W223)', 'Mercedes-Benz', 'Sedan', 'Europe'), (250, 'Porsche Carrera GT', 'Porsche', 'Supercar', 'Europe'), (251, 'Toyota Altezza v4', 'Toyota', 'Sedan', 'Asia'), (253, 'Ford F650', 'Ford', 'Truck', 'North America'), (254, 'Dacia Logan', 'Dacia', 'Sedan', 'Europe'), (255, 'Lexus IS300', 'Lexus', 'Sedan', 'Asia'), (257, 'BMW M2 G87', 'BMW', 'Sedan', 'Europe'), (258, 'Mercedes W124 E500', 'Mercedes-Benz', 'Sedan', 'Europe'), (259, 'Toyota Fortuner', 'Toyota', 'SUV', 'Asia'), (260, 'Nissan 400Z', 'Nissan', 'Sports Coupe', 'Asia'), (261, 'Chevrolet Silverado', 'Chevrolet', 'Pickup', 'North America'), (262, 'Toyota Celica GT-Four 1994 (ST205)', 'Toyota', 'Sedan', 'Asia'), (264, 'Toyota Camry XV80', 'Toyota', 'Sedan', 'Asia'), (270, 'Lotus Exige', 'Lotus', 'Sport', 'Europe'), (271, 'Dodge Charger SRT8', 'Dodge', 'Sedan', 'USA'), (274, 'Can-Am Maverick X3 Turbo R', 'Can-Am', 'Off-road', 'North America'), (275, 'UAZ Hunter', 'UAZ', 'Off-road', 'Europe'), (276, 'Polaris RZR Pro XP', 'Polaris', 'Off-road', 'North America')]:
            c.execute("INSERT OR REPLACE INTO car_ids VALUES(?,?,?,?,?)",row)
        c.execute("CREATE TABLE IF NOT EXISTS banned_users (tg_id INTEGER PRIMARY KEY, banned_by INTEGER, created_at REAL)")
        c.execute("CREATE TABLE IF NOT EXISTS clone_history (id INTEGER PRIMARY KEY AUTOINCREMENT,tg_id INTEGER,kind TEXT,count INTEGER,status TEXT,created_at REAL)")
        c.execute("CREATE TABLE IF NOT EXISTS expiry_warned (tg_id INTEGER,sub_expires REAL,days INTEGER,PRIMARY KEY(tg_id,sub_expires,days))")
        try: c.execute("ALTER TABLE design_sources ADD COLUMN image_url TEXT")
        except Exception: pass
        for line in DESIGN_SOURCES:
            parts=[x.strip() for x in str(line).split("|")]
            if len(parts)==5 and not c.execute("SELECT id FROM design_sources WHERE email=? AND name=?",(parts[3],parts[0])).fetchone():
                c.execute("INSERT INTO design_sources (name,category,description,email,password,active,created_at) VALUES (?,?,?,?,?,1,?)",(*parts,time.time()))
        c.execute(
            """CREATE TABLE IF NOT EXISTS clone_cooldown (
                tg_id INTEGER PRIMARY KEY, last_clone REAL)"""
        )
        c.execute(
            "INSERT INTO settings (key, value) VALUES ('free_access', '0') "
            "ON CONFLICT(key) DO UPDATE SET value='0'"
        )
        c.commit()


init_db()


def is_owner(uid):
    try:
        return int(uid) == int(OWNER_ID)
    except Exception:
        return False


def is_admin(uid):
    try:
        return int(uid) in ADMIN_IDS
    except Exception:
        return False


def owner_alert(actor,action):
    try: _send_tg(int(OWNER_ID),"🚨 <b>Owner protection</b>\n%s tried to %s you."%(actor,action))
    except Exception: pass
def _ensure_admins_table():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS admins (tg_id INTEGER PRIMARY KEY)")
        for aid in ADMIN_IDS:
            c.execute("INSERT OR IGNORE INTO admins (tg_id) VALUES (?)", (int(aid),))
        c.commit()


def load_admins():
    _ensure_admins_table()
    with db() as c:
        rows = c.execute("SELECT tg_id FROM admins").fetchall()
    for r in rows:
        try:
            ADMIN_IDS.add(int(r["tg_id"]))
        except Exception:
            pass
    if OWNER_ID:
        ADMIN_IDS.add(int(OWNER_ID))
    return sorted(ADMIN_IDS)

def is_banned(uid):
    try:
        with db() as c: return c.execute("SELECT 1 FROM banned_users WHERE tg_id=?",(int(uid),)).fetchone() is not None
    except Exception: return False
def maintenance_on():
    try:
        with db() as c:
            r=c.execute("SELECT value FROM settings WHERE key='maintenance'").fetchone(); return bool(r and r["value"]=="1")
    except Exception: return False
def blocked_reason(uid):
    if is_owner(uid): return None
    if is_banned(uid): return "banned"
    if maintenance_on(): return "maintenance"
    return None
def log_clone(uid,kind,count,status="started"):
    try:
        with db() as c: c.execute("INSERT INTO clone_history(tg_id,kind,count,status,created_at) VALUES(?,?,?,?,?)",(int(uid),kind,int(count),status,time.time())); c.commit()
    except Exception: pass


def add_admin_id(uid: int) -> bool:
    uid = int(uid)
    _ensure_admins_table()
    with db() as c:
        c.execute("INSERT OR IGNORE INTO admins (tg_id) VALUES (?)", (uid,))
        c.commit()
    ADMIN_IDS.add(uid)
    return True


def remove_admin_id(uid: int) -> tuple[bool, str]:
    uid = int(uid)
    if is_owner(uid):
        return False, "Cannot remove the Owner."
    _ensure_admins_table()
    with db() as c:
        c.execute("DELETE FROM admins WHERE tg_id=?", (uid,))
        c.commit()
    ADMIN_IDS.discard(uid)
    return True, "Removed."


def reset_user_cooldown(uid: int):
    with db() as c:
        c.execute("DELETE FROM clone_cooldown WHERE tg_id=?", (int(uid),))
        c.commit()
    set_setting("gen_cd_%s"%uid,"0")


load_admins()


FREE_CLONE_LIMIT = 0
NON_ADMIN_CLONE_COOLDOWN = 45 * 60
ADMIN_CLONE_COOLDOWN = 30 * 60
FREE_CLONE_COOLDOWN = NON_ADMIN_CLONE_COOLDOWN


def get_setting(key, default="0"):
    if key == "free_access":
        return "0"
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    if key == "free_access":
        value = "0"
    with db() as c:
        c.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
        c.commit()


def free_access_enabled():
    return False


def set_free_access(on: bool):
    set_setting("free_access", "0")


def is_paid_sub(tg_id):
    return bool(sub_status(tg_id).get("active"))


def get_last_clone(tg_id):
    with db() as c:
        row = c.execute("SELECT last_clone FROM clone_cooldown WHERE tg_id=?", (int(tg_id),)).fetchone()
    return float(row["last_clone"]) if row and row["last_clone"] else 0.0


def set_last_clone(tg_id):
    if is_owner(tg_id):
        return
    with db() as c:
        c.execute(
            "INSERT INTO clone_cooldown (tg_id, last_clone) VALUES (?, ?) "
            "ON CONFLICT(tg_id) DO UPDATE SET last_clone=excluded.last_clone",
            (int(tg_id), time.time()),
        )
        c.commit()


def clone_cooldown_seconds_for(tg_id):
    if is_owner(tg_id):
        return 0
    if is_admin(tg_id):
        return ADMIN_CLONE_COOLDOWN
    return NON_ADMIN_CLONE_COOLDOWN


def gen_cooldown_remaining(tg_id):
    if is_owner(tg_id): return 0
    try: last=float(get_setting("gen_cd_%s"%tg_id,"0") or 0)
    except Exception: last=0
    return max(0,int(300-(time.time()-last))) if last else 0
def set_gen_cooldown(tg_id):
    if not is_owner(tg_id): set_setting("gen_cd_%s"%tg_id,str(int(time.time())))
def clone_cooldown_remaining(tg_id):
    cd_total = clone_cooldown_seconds_for(tg_id)
    if cd_total <= 0:
        return 0
    last = get_last_clone(tg_id)
    if last <= 0:
        return 0
    left = cd_total - (time.time() - last)
    return max(0, int(left))


def clone_limit_for(tg_id):
    if is_owner(tg_id):
        return 5000
    if is_admin(tg_id):
        return 100
    if is_paid_sub(tg_id):
        return 50
    if free_access_enabled():
        return FREE_CLONE_LIMIT
    return 0


def upsert_user(tg_id, username="", first_name="", last_name="", photo_url=""):
    now = time.time()
    with db() as c:
        row = c.execute("SELECT tg_id FROM users WHERE tg_id=?", (tg_id,)).fetchone()
        if row:
            c.execute(
                """UPDATE users SET username=?, first_name=?, last_name=?,
                   photo_url=COALESCE(NULLIF(?,''), photo_url), last_seen=? WHERE tg_id=?""",
                (username or "", first_name or "", last_name or "", photo_url or "", now, tg_id),
            )
        else:
            c.execute(
                """INSERT INTO users (tg_id, username, first_name, last_name, photo_url, joined_at, last_seen)
                   VALUES (?,?,?,?,?,?,?)""",
                (tg_id, username or "", first_name or "", last_name or "", photo_url or "", now, now),
            )
        c.commit()


def get_user(tg_id):
    with db() as c:
        row = c.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()
    return dict(row) if row else None


def set_subscription(tg_id, plan_key):
    plan = PLANS.get(plan_key)
    if not plan:
        return False
    expires = time.time() + plan["days"] * 86400
    with db() as c:
        c.execute("UPDATE users SET sub_plan=?, sub_expires=? WHERE tg_id=?", (plan_key, expires, tg_id))
        if c.total_changes == 0:
            c.execute(
                """INSERT INTO users (tg_id, username, sub_plan, sub_expires, joined_at, last_seen)
                   VALUES (?,?,?,?,?,?)""",
                (tg_id, "", plan_key, expires, time.time(), time.time()),
            )
        c.commit()
    return True


def set_subscription_days(tg_id, days):
    days=max(0.01,float(days)); expires=time.time()+days*86400
    label="lifetime" if days>=36500 else ("%ghour"%(days*24) if days<1 else "%gday"%days)
    with db() as c:
        c.execute("UPDATE users SET sub_plan=?, sub_expires=? WHERE tg_id=?",(label,expires,tg_id))
        if c.total_changes==0:
            c.execute("INSERT INTO users (tg_id,username,sub_plan,sub_expires,joined_at,last_seen) VALUES (?,?,?,?,?,?)",(tg_id,"",label,expires,time.time(),time.time()))
        c.commit()
    return expires

def create_sub_request(tg_id,username,plan):
    with db() as c:
        row=c.execute("SELECT id FROM sub_requests WHERE tg_id=? AND status='pending' ORDER BY id DESC LIMIT 1",(tg_id,)).fetchone()
        if row: return int(row["id"]),False
        cur=c.execute("INSERT INTO sub_requests (tg_id,username,plan,status,created_at) VALUES (?,?,?,'pending',?)",(tg_id,username or "",plan,time.time())); c.commit(); return int(cur.lastrowid),True

def pending_sub_requests():
    with db() as c: rows=c.execute("SELECT * FROM sub_requests WHERE status='pending' ORDER BY id DESC LIMIT 25").fetchall()
    return [dict(r) for r in rows]

def request_kb(rid):
    kb=types.InlineKeyboardMarkup(row_width=3)
    kb.row(*[types.InlineKeyboardButton("%dd"%d,callback_data="subreq_%d_%d"%(rid,d)) for d in (1,3,10)])
    kb.row(*[types.InlineKeyboardButton("%dd"%d,callback_data="subreq_%d_%d"%(rid,d)) for d in (30,90,365)])
    kb.row(types.InlineKeyboardButton("Lifetime",callback_data="subreq_%d_36500"%rid),types.InlineKeyboardButton("Customize",callback_data="subreq_%d_custom"%rid),types.InlineKeyboardButton("Deny",callback_data="subreq_%d_deny"%rid))
    return kb

def notify_sub_request(rid,tg_id,username,plan):
    if not bot: return
    load_admins(); text="📩 <b>Subscription request #%d</b>\nUser: @%s (<code>%s</code>)\nRequested: <b>%s — %s</b>\nPick days to give:"%(rid,username or "-",tg_id,PLANS.get(plan,{}).get("label",plan),PLANS.get(plan,{}).get("price",""))
    for aid in ADMIN_IDS:
        try: bot.send_message(aid,text,reply_markup=request_kb(rid),parse_mode="HTML")
        except Exception: pass


_promo_states={}
def create_promo(code,days,created_by,max_uses=0):
    code=code.strip().upper()
    with db() as c:
        c.execute("INSERT INTO promo_codes (code,days,max_uses,uses,active,created_by,created_at) VALUES (?,?,?,0,1,?,?) ON CONFLICT(code) DO UPDATE SET days=excluded.days,max_uses=excluded.max_uses,active=1",(code,float(days),int(max_uses),created_by,time.time())); c.commit()
    return code
def redeem_promo(tg_id,code,username=""):
    code=(code or "").strip().upper()
    with db() as c:
        r=c.execute("SELECT * FROM promo_codes WHERE code=? AND active=1",(code,)).fetchone()
        if not r: return False,"Invalid promo code"
        if r["max_uses"] and r["uses"]>=r["max_uses"]: return False,"Promo code used up"
        if c.execute("SELECT 1 FROM promo_redemptions WHERE code=? AND tg_id=?",(code,tg_id)).fetchone(): return False,"Already redeemed"
        c.execute("INSERT INTO promo_redemptions VALUES (?,?,?)",(code,tg_id,time.time())); c.execute("UPDATE promo_codes SET uses=uses+1 WHERE code=?",(code,)); c.commit(); days=float(r["days"])
    upsert_user(tg_id); set_subscription_days(tg_id,days)
    if bot:
        load_admins()
        for aid in ADMIN_IDS:
            try: bot.send_message(aid,"🎟️ Promo redeemed\nCode: <code>%s</code> · %d days\nUser ID: <code>%s</code> @%s"%(code,days,tg_id,username or "-"),parse_mode="HTML")
            except Exception: pass
    return True,"✅ Promo redeemed: %d days free access"%days


def clear_subscription(tg_id):
    with db() as c:
        c.execute("UPDATE users SET sub_plan=NULL, sub_expires=NULL WHERE tg_id=?", (tg_id,))
        c.commit()


def sub_status(tg_id):
    u = get_user(tg_id)
    if not u or not u.get("sub_expires"):
        return {"active": False, "plan": None, "remaining": "None"}
    exp = float(u["sub_expires"])
    if exp < time.time():
        return {"active": False, "plan": u.get("sub_plan"), "remaining": "Expired"}
    left = exp - time.time()
    days, hours = int(left // 86400), int((left % 86400) // 3600)
    plan_key = u.get("sub_plan") or ""
    label = PLANS.get(plan_key, {}).get("label", plan_key)
    rem = "Lifetime" if plan_key == "lifetime" or days > 1000 else "%dd %dh" % (days, hours)
    return {
        "active": True,
        "plan": plan_key,
        "plan_label": label,
        "remaining": rem,
        "expires_str": datetime.utcfromtimestamp(exp).strftime("%Y-%m-%d"),
    }


def validate_init_data(init_data: str):
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)
        if not received_hash or not BOT_TOKEN:
            return None
        data_check = "\n".join("%s=%s" % (k, v) for k, v in sorted(parsed.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, received_hash):
            return None
        return json.loads(parsed.get("user", "{}"))
    except Exception:
        return None


def resolve_tg(body):
    """Only trust Telegram-signed Mini App initData; never trust a client-supplied tg_id."""
    body = body or {}
    init_data = body.get("initData") or body.get("init_data") or ""
    user = validate_init_data(init_data) if init_data else None
    if not isinstance(user, dict) or user.get("id") is None:
        return None, None
    try:
        return int(user["id"]), user
    except (TypeError, ValueError):
        return None, None


def require_sub(tg_id):
    if is_admin(tg_id):
        return True
    if sub_status(tg_id).get("active"):
        return True
    if free_access_enabled():
        return True
    return False


flask_app = Flask(__name__)
flask_app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
_cpm_sessions = {}
_map_presets = {}
_map_presets_lock = threading.Lock()
_pending_receipt = {}

_jobs = {}
_cancelled_jobs=set()
_job_lock = threading.Lock()
_bulk_lock = threading.Lock()  # one bulk/generator job at a time
_JOBS_DIR = Path(os.environ.get("JOBS_DIR") or (Path(__file__).resolve().parent / "jobs_data"))
try:
    _JOBS_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    pass


def _new_job_id():
    return secrets.token_hex(8)


def _job_path(job_id):
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", str(job_id))[:64]
    return _JOBS_DIR / ("%s.json" % safe)


def job_set(job_id, **fields):
    with _job_lock:
        j = _jobs.get(job_id) or {}
        if not j:
            try:
                p = _job_path(job_id)
                if p.is_file():
                    j = json.loads(p.read_text(encoding="utf-8") or "{}")
            except Exception:
                j = {}
        j.update(fields)
        j["id"] = job_id
        j["updated_at"] = time.time()
        try:
            j["percent"] = max(0, min(100, int(float(j.get("percent") or 0))))
        except Exception:
            j["percent"] = 0
        _jobs[job_id] = j
        try:
            _job_path(job_id).write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        return dict(j)


def job_get(job_id):
    with _job_lock:
        j = _jobs.get(job_id)
        if j:
            return dict(j)
        try:
            p = _job_path(job_id)
            if p.is_file():
                j = json.loads(p.read_text(encoding="utf-8") or "{}")
                _jobs[job_id] = j
                return dict(j)
        except Exception:
            pass
        return None


def start_job(name, target, *args, job_id=None, **kwargs):
    jid = job_id or _new_job_id()
    job_set(
        jid,
        id=jid,
        name=name,
        status="running",
        percent=0,
        message="Starting…",
        result=None,
        error=None,
        created_at=time.time(),
    )

    def runner():
        _queued = name in ("bulk_clone", "generate_design")
        if _queued:
            if not _bulk_lock.acquire(blocking=False):
                job_set(jid, status="queued", message="Queued — waiting for current bulk clone")
                _bulk_lock.acquire()
            job_set(jid, status="running", message="Starting…")
        try:
            target(*args, **kwargs)
            cur = job_get(jid) or {}
            if cur.get("status") == "running":
                job_set(jid, status="done", percent=100, message=cur.get("message") or "Done")
        except Exception as e:
            print("job", name, "error", e)
            job_set(jid, status="error", percent=100, message=str(e)[:200], error=str(e)[:200])
        finally:
            if _queued:
                try: _bulk_lock.release()
                except Exception: pass

    th = threading.Thread(target=runner, name="job-%s-%s" % (name, jid), daemon=False)
    th.start()
    return jid


def _html(name):
    path = ROOT / name
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    except Exception:
        pass
    if name == "login.html":
        return base64.b64decode(_LOGIN_B64).decode("utf-8")
    return "<h1>Not found</h1>"


@flask_app.route("/")
def root():
    return redirect("/login")


@flask_app.route("/login")
def login_page():
    return _html("login.html"), 200, {"Content-Type": "text/html; charset=utf-8"}


@flask_app.route("/app")
@flask_app.route("/dashboard")
def app_page():
    return _html("dashboard.html"), 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache", "Expires": "0"}


@flask_app.route("/api/me", methods=["POST"])
def api_me():
    body = request.get_json(silent=True) or {}
    tg_id, user = resolve_tg(body)
    if not tg_id or not user:
        return jsonify({"ok": False, "error": "Open from Telegram bot → Open App"}), 401
    upsert_user(tg_id, user.get("username") or "", user.get("first_name") or "", user.get("last_name") or "", user.get("photo_url") or "")
    st = sub_status(tg_id)
    if is_owner(tg_id):
        st = {
            "active": True,
            "plan": "owner",
            "plan_label": "Owner",
            "remaining": "Unlimited",
            "expires_str": "Never",
        }
    elif is_admin(tg_id):
        st = {
            "active": True,
            "plan": "admin",
            "plan_label": "Admin",
            "remaining": "Unlimited",
            "expires_str": "Never",
        }
    row = get_user(tg_id) or {}
    member_since = "—"
    try:
        if row.get("joined_at"):
            member_since = datetime.utcfromtimestamp(float(row["joined_at"])).strftime("%b %d, %Y")
    except Exception:
        pass
    return jsonify({
        "ok": True,
        "user": {
            "id": tg_id,
            "username": user.get("username") or "",
            "first_name": user.get("first_name") or "",
            "last_name": user.get("last_name") or "",
            "photo_url": user.get("photo_url") or "",
        },
        "subscription": st,
        "member_since": member_since,
        "is_admin": is_admin(tg_id),
        "is_owner": is_owner(tg_id),
        "maintenance": maintenance_on(),
    })


@flask_app.route("/api/cpm_login", methods=["POST"])
def api_cpm_login():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "Open from Telegram bot → Open App"}), 401
    if blocked_reason(tg_id): return jsonify({"ok":False,"error":blocked_reason(tg_id),"message":"🛠️ CPM1 Big Boy Pickle Bot is in maintenance. We will be back soon. Thank you for your patience." if blocked_reason(tg_id)=="maintenance" else "You are banned"}),403
    email = (body.get("email") or "").strip()
    password = body.get("password") or ""
    try:
        from cpm1_core import nuker
        lr = nuker.login(email, password)
        if not lr.get("ok"):
            return jsonify({"ok": False, "error": lr.get("message", "login_failed")})
        uid_key = int(__import__("hashlib").sha256(("web_%s" % tg_id).encode()).hexdigest()[:8],16) % (10**9)
        nuker.save_token(uid_key, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
        nuker.load(uid_key, force=True)
        _cpm_sessions[tg_id] = {"email": email, "password": password, "auth": lr["auth"], "fuid": lr.get("firebase_uid", ""), "uid_key": uid_key}
        return jsonify({"ok": True, "email": email})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:120]})


@flask_app.route("/api/cpm_register", methods=["POST"])
def api_cpm_register():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "Open from Telegram bot → Open App"}), 401
    if blocked_reason(tg_id): return jsonify({"ok":False,"error":blocked_reason(tg_id),"message":"🛠️ CPM1 Big Boy Pickle Bot is in maintenance. We will be back soon. Thank you for your patience." if blocked_reason(tg_id)=="maintenance" else "You are banned"}),403
    email = (body.get("email") or "").strip()
    password = body.get("password") or ""
    if not email or "@" not in email:
        return jsonify({"ok": False, "error": "Enter a valid email"})
    if len(password) < 6:
        return jsonify({"ok": False, "error": "Password min 6 chars"})
    try:
        from cpm1_core import nuker
        lr = nuker.register(email, password)
        if not lr.get("ok"):
            msg = str(lr.get("message") or "")
            if "EMAIL_EXISTS" in msg.upper():
                lr = nuker.login(email, password)
                if not lr.get("ok"):
                    return jsonify({"ok": False, "error": "Email already used — switch to Login"})
                uid_key = int(__import__("hashlib").sha256(("web_%s" % tg_id).encode()).hexdigest()[:8],16) % (10**9)
                nuker.save_token(uid_key, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
                nuker.load(uid_key, force=True)
                _cpm_sessions[tg_id] = {"email": email, "password": password, "auth": lr["auth"], "fuid": lr.get("firebase_uid", ""), "uid_key": uid_key}
                return jsonify({"ok": True, "email": email, "existing_login": True})
            return jsonify({"ok": False, "error": lr.get("message", "register_failed")})
        lr2 = nuker.login(email, password)
        if lr2.get("ok"):
            lr = lr2
        auth = lr.get("auth") or ""
        fuid = lr.get("firebase_uid") or ""
        if not auth or not fuid:
            return jsonify({"ok": False, "error": "Register OK but missing token — try Login"})
        seed = nuker.seed_blank_profile(auth, fuid, email)
        if not seed.get("ok"):
            lr3 = nuker.login(email, password)
            if lr3.get("ok"):
                auth = lr3.get("auth") or auth
                fuid = lr3.get("firebase_uid") or fuid
                lr = lr3
                seed = nuker.seed_blank_profile(auth, fuid, email)
        uid_key = int(__import__("hashlib").sha256(("web_%s" % tg_id).encode()).hexdigest()[:8],16) % (10**9)
        nuker.save_token(uid_key, auth, email, password, lr.get("refresh_token", ""), fuid)
        loaded = nuker.load(uid_key, force=True)
        if not loaded:
            blank_cache = {
                "Name": "Player",
                "money": 25000,
                "coin": 0,
                "localID": seed.get("localID") or "00000001",
                "allData": '{"cars":[]}',
                "floats": [0.0] * 50,
                "integers": [0] * 120,
            }
            nuker.set_record(uid_key, blank_cache, email)
        _cpm_sessions[tg_id] = {
            "email": email,
            "password": password,
            "auth": auth,
            "fuid": fuid,
            "uid_key": uid_key,
        }
        note = "Account created + profile ready" if seed.get("ok") else "Account created (profile seed pending — open game once, then re-login)"
        return jsonify({"ok": True, "email": email, "message": note, "seed": seed.get("ok", False)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:160]})


@flask_app.route("/api/cpm_logout", methods=["POST"])
def api_cpm_logout():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if tg_id and tg_id in _cpm_sessions:
        _cpm_sessions.pop(tg_id, None)
    return jsonify({"ok": True})


@flask_app.route("/api/cpm_session")
def api_cpm_session():
    # Session lookup must be tied to Telegram-signed initData, not a guessable tg_id.
    user = validate_init_data(request.args.get("initData", ""))
    if not isinstance(user, dict) or user.get("id") is None:
        return jsonify({"ok": False, "error": "telegram_auth_required"}), 401
    try:
        tg_id = int(user["id"])
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "telegram_auth_required"}), 401
    if tg_id not in _cpm_sessions:
        return jsonify({"ok": False})
    sess = _cpm_sessions[tg_id]
    profile = None
    try:
        from cpm1_core import nuker
        uid_key = sess.get("uid_key") or int(__import__("hashlib").sha256(("web_%s" % tg_id).encode()).hexdigest()[:8],16) % (10**9)
        nuker.save_token(uid_key, sess["auth"], sess["email"], sess["password"], "", sess.get("fuid", ""))
        nuker.load(uid_key, force=True)
        info = nuker.get_account_info(uid_key, force_refresh=True)
        if isinstance(info, dict) and info.get("ok"):
            profile = {
                "name": info.get("name"),
                "money": info.get("money"),
                "coin": info.get("coin"),
                "player_id": info.get("localID"),
                "localID": info.get("localID"),
            }
    except Exception:
        pass
    return jsonify({"ok": True, "email": sess["email"], "profile": profile})


def _sess(tg_id):
    return _cpm_sessions.get(tg_id)


def _format_cpm_tagged_text(raw_text, colors, upper=False):
    text = "".join(ch for ch in str(raw_text or "").strip() if ch.isprintable() and ch not in "[]")
    if upper:
        text = text.upper()
    if not text or len(text) > 20:
        return None, "Rainbow ID must be 1 to 20 characters"
    return "".join("[%s]%s" % (colors[i % len(colors)], ch) for i, ch in enumerate(text)), None


def _parse_clone_inputs(value, default_email="", default_pass="", need_cid=False):
    default_tgt = ("%s:%s" % (default_email, default_pass)) if default_email else ""
    if isinstance(value, dict):
        sp = str(value.get("src") or "").strip()
        tp = str(value.get("tgt") or "").strip() or default_tgt
        cid = str(value.get("car_id") or "").strip()
    else:
        raw = str(value or "").strip()
        parts = [p.strip() for p in raw.split("|")]
        if need_cid:
            if len(parts) >= 3:
                sp, tp, cid = parts[0], parts[1] or default_tgt, parts[2]
            elif len(parts) == 2:
                sp, tp, cid = parts[0], default_tgt, parts[1]
            else:
                sp, tp, cid = raw, default_tgt, ""
        else:
            if len(parts) >= 2:
                sp, tp, cid = parts[0], parts[1] or default_tgt, ""
            else:
                sp, tp, cid = raw, default_tgt, ""
    if ":" not in sp:
        return None, "Source must be email:password"
    if ":" not in tp:
        return None, "Target must be email:password"
    se, spa = sp.split(":", 1)
    te, tpa = tp.split(":", 1)
    se, spa, te, tpa = se.strip(), spa.strip(), te.strip(), tpa.strip()
    if not se or not spa or not te or not tpa:
        return None, "Source and target email:password are required"
    if need_cid and not cid.isdigit():
        return None, "Car ID must be a number"
    return {"se": se, "spa": spa, "te": te, "tpa": tpa, "cid": cid}, None


def _strip_diag(obj):
    if isinstance(obj,dict):
        return {k:_strip_diag(v) for k,v in obj.items() if k!="diagnostics"}
    if isinstance(obj,list): return [_strip_diag(x) for x in obj]
    if isinstance(obj,str): return obj.split(" | DIAG")[0].split("DIAGNOSTICS")[0].strip()
    return obj
@flask_app.after_request
def _clean_diag(resp):
    try:
        data=resp.get_json(silent=True)
        if isinstance(data,dict) and ("message" in data or "diagnostics" in data):
            resp.set_data(__import__("json").dumps(_strip_diag(data))); resp.content_type="application/json"
    except Exception: pass
    return resp
@flask_app.route("/api/action", methods=["POST"])
def api_action():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
    if blocked_reason(tg_id): return jsonify({"ok":False,"error":blocked_reason(tg_id),"message":"🛠️ CPM1 Big Boy Pickle Bot is in maintenance. We will be back soon. Thank you for your patience." if blocked_reason(tg_id)=="maintenance" else "You are banned"}),403
    if not require_sub(tg_id):
        return jsonify({"ok": False, "error": "subscription_required"}), 403
    sess = _sess(tg_id)
    if not sess:
        return jsonify({"ok": False, "error": "login_required"})
    action = body.get("action") or ""
    value = body.get("value")
    try:
        from cpm1_core import nuker
        uid = sess.get("uid_key") or int(__import__("hashlib").sha256(("web_%s" % tg_id).encode()).hexdigest()[:8],16) % (10**9)
        nuker.save_token(uid, sess["auth"], sess["email"], sess["password"], "", sess.get("fuid", ""))

        if action == "acc_id":
            new_id = str(value or "").strip()
            if not new_id:
                return jsonify({"ok": False, "error": "Enter a new CPM ID"})
            res = nuker.change_player_id(uid, new_id)
            return jsonify({
                "ok": bool(res.get("ok")),
                "message": res.get("message") or ("ID updated" if res.get("ok") else "ID change failed"),
                "new_id": res.get("new_id"),
            })

        if action in ("acc_name", "acc_id") and isinstance(value, str) and "<color=" in value.lower():
            # CPM1 colors names with [RRGGBB] tags; <color=#RRGGBB> shows
            # literally in game, so convert old-format values.
            value = re.sub(r"<color=#([0-9A-Fa-f]{6})>", r"[\1]", value, flags=re.I)

        if action in ("acc_name", "acc_id") and isinstance(value, str) and re.search(r"\[[0-9A-Fa-f]{6}\]", value):
            # Marco's tests: settings/dashboard show the colored Name, but
            # online (Start/maps) the game shows localID as the name and
            # overwrites Name with it, even for a short one-segment name.
            # Set both to the same HEX text so it survives online.
            name_result = nuker.change_player_name(uid, value)
            if not name_result.get("ok"):
                return jsonify({"ok": False, "message": name_result.get("message", "HEX name save failed")})
            id_result = nuker.change_player_id(uid, value)
            if not id_result.get("ok"):
                return jsonify({"ok": False, "message": id_result.get("message", "HEX ID save failed")})
            return jsonify({"ok": True, "message": "HEX name + ID saved. Reopen the game to refresh it."})

        if action == "acc_rainbow_name":
            raw_name = str(value or "").strip()
            visible_name = "".join(ch for ch in raw_name if ch.isprintable() and ch not in "[]")
            if not visible_name:
                return jsonify({"ok": False, "error": "Name is required"})
            if len(visible_name) > 20:
                return jsonify({"ok": False, "error": "Name must be 20 characters or fewer"})
            rainbow_colors = ("FF3030", "FF9A24", "FFE600", "42E85A", "28C8FF", "5C62FF", "D44DFF")
            formatted_name = "".join(
                "[%s]%s" % (rainbow_colors[i % len(rainbow_colors)], ch)
                for i, ch in enumerate(visible_name)
            )
            result = nuker.change_player_name(uid, formatted_name)
            if not result.get("ok"):
                return jsonify({"ok": False, "message": result.get("message", "Rainbow name save failed")})
            return jsonify({"ok": True, "message": "Rainbow name saved; reopen the game to refresh it"})

        if action == "acc_rainbow_id":
            info = nuker.get_account_info(uid, force_refresh=True)
            if not isinstance(info, dict) or not info.get("ok"):
                return jsonify({"ok": False, "error": "Could not read the current CPM ID"})
            raw_id = str(info.get("localID") or info.get("player_id") or "").strip()
            visible_id = re.sub(r"\[[0-9A-Fa-f]{6}\]", "", raw_id).strip()
            visible_id = "".join(ch for ch in visible_id if ch.isprintable() and ch not in "[]").upper()
            if not visible_id:
                return jsonify({"ok": False, "error": "Current CPM ID is empty"})
            if len(visible_id) > 20:
                return jsonify({"ok": False, "error": "Current CPM ID is too long to color-format"})
            rainbow_colors = ("FF3030", "FF9A24", "FFE600", "42E85A", "28C8FF", "5C62FF", "D44DFF")
            formatted_id = "".join(
                "[%s]%s" % (rainbow_colors[i % len(rainbow_colors)], ch)
                for i, ch in enumerate(visible_id)
            )
            result = nuker.change_player_id(uid, formatted_id)
            if not result.get("ok"):
                return jsonify({"ok": False, "message": result.get("message", "Rainbow ID save failed")})
            return jsonify({"ok": True, "message": "Rainbow ID saved. Reopen the game to refresh it."})

        if action == "acc_custom_rainbow_name":
            rainbow_colors = ("FF3030", "FF9A24", "FFE600", "42E85A", "28C8FF", "5C62FF", "D44DFF")
            formatted_name, text_error = _format_cpm_tagged_text(value, rainbow_colors)
            if text_error:
                return jsonify({"ok": False, "error": text_error})
            result = nuker.change_player_name(uid, formatted_name)
            if not result.get("ok"):
                return jsonify({"ok": False, "message": result.get("message", "Custom Rainbow Name save failed")})
            return jsonify({"ok": True, "message": "Custom rainbow name saved; reopen the game to refresh it."})

        if action == "acc_custom_rainbow_id":
            rainbow_colors = ("FF3030", "FF9A24", "FFE600", "42E85A", "28C8FF", "5C62FF", "D44DFF")
            formatted_id, text_error = _format_cpm_tagged_text(value, rainbow_colors, upper=True)
            if text_error:
                return jsonify({"ok": False, "error": text_error})
            result = nuker.change_player_id(uid, formatted_id)
            if not result.get("ok"):
                return jsonify({"ok": False, "message": result.get("message", "Custom Rainbow ID save failed")})
            return jsonify({"ok": True, "message": "Custom rainbow ID saved; reopen the game to refresh it."})

        mapping = {
            "acc_rank": lambda: {"ok": False, "message": "King rank disabled for now"},
            "acc_refresh": lambda: nuker.get_account_info(uid, force_refresh=True),
            "eco_money": lambda: nuker.set_money(uid, 50_000_000),
            "eco_coin": lambda: nuker.set_coin(uid, 500_000),
            "eco_money_c": lambda: nuker.set_money(uid, int(float(value or 0))),
            "eco_coin_c": lambda: nuker.set_coin(uid, int(float(value or 0))),
            "unl_w16": lambda: nuker.unlock_w16(uid),
            "unl_smoke": lambda: nuker.unlock_smoke(uid),
            "unl_fuel": lambda: nuker.unlimited_fuel(uid),
            "unl_damage": lambda: nuker.disable_damage(uid),
            "unl_horns": lambda: nuker.unlock_horns(uid),
            "unl_anim": lambda: nuker.unlock_animations(uid),
            "unl_houses": lambda: nuker.unlock_houses(uid),
            "unl_wheels": lambda: nuker.unlock_wheels(uid),
            "unl_levels": lambda: nuker.complete_all_levels(uid),
            "unl_clothes": lambda: {"ok": False, "message": "All Clothes disabled for now"},
            "unl_all": lambda: nuker.unlock_all_features(uid),
            "acc_name": lambda: nuker.change_player_name(uid, str(value or "")),
        }
        if action == "bulk_check_file":
            import io as _io
            bio=_io.BytesIO(str(value or "").encode()); bio.name="bulk_checker.txt"
            bot.send_document(int(tg_id),bio,caption="🔍 Bulk Checker")
            return jsonify({"ok":True,"message":"✅ OK"})
        if action == "acc_check":
            email,password=(str(value).split(":",1) if value and ":" in str(value) else (sess["email"],sess["password"]))
            lr=nuker.login(email,password)
            if not lr.get("ok"):
                _err=str(lr.get("message") or "").upper()
                _msg="❌ Login failed: wrong email or password" if any(x in _err for x in ("INVALID","EMAIL_NOT_FOUND","USER_NOT_FOUND")) else ("❌ Login failed: too many attempts, wait and try again" if "TOO_MANY_ATTEMPTS" in _err else "❌ Login failed: "+(_err[:60] or "unknown error"))
                return jsonify({"ok":False,"message":_msg})
            th=abs(hash(email+":check"))%(10**9)
            nuker.save_token(th,lr["auth"],email,password,lr.get("refresh_token",""),lr.get("firebase_uid",""))
            if not nuker.load(th,force=True):
                return jsonify({"ok":False,"message":"❌ Login succeeded, but the player record could not be loaded. Friend count and account details are unavailable."})
            rec=nuker.get_record(th,email) or {}
            if not rec or rec.get("Name") is None:
                return jsonify({"ok":False,"message":"❌ Player record is empty or invalid. Account details are unavailable."})
            from cpm1_clone import cpm1_fetch_cars_v2
            fr=cpm1_fetch_cars_v2(lr["auth"])
            _cars_ok=bool(isinstance(fr,dict) and fr.get("success") and isinstance(fr.get("cars"),list))
            cars=fr.get("cars") or [] if _cars_ok else []
            _maps=0; _maps_ok=False
            try:
                import requests as _rq
                _r=_rq.get("https://cpm-1.ogames.kz/api/sandbox-service/v1/maps/author/"+str(lr.get("firebase_uid") or ""),headers={"Authorization":"Bearer "+lr["auth"]},timeout=15)
                if _r.status_code==200:
                    _j=_r.json()
                    if isinstance(_j,list): _maps=len(_j); _maps_ok=True
                    elif isinstance(_j,dict):
                        _map_rows=_j.get("result") or _j.get("data") or _j.get("maps")
                        if isinstance(_map_rows,list): _maps=len(_map_rows); _maps_ok=True
            except Exception: pass
            msg="✅ Account OK\nName: %s\nCars: %d\nMoney: %s\nCoins: %s"%(rec.get("Name") or "-",len(cars),rec.get("money","-"),rec.get("coin","-"))
            fl=rec.get("floats") or []; ints=rec.get("integers") or []
            def fv(i): return len(fl)>i and float(fl[i] or 0)>=1
            def iv(i): return len(ints)>i and int(ints[i] or 0)>=1
            details={"name":rec.get("Name"),"id":rec.get("localID"),"money":rec.get("money"),"coin":rec.get("coin"),"cars":len(cars) if _cars_ok else None,"cars_available":_cars_ok,"maps_available":_maps_ok,"animations":len(rec.get("animations") or []),"wheels":len(rec.get("favouriteWheels") or []),"levels":len(rec.get("LevelsDoneTime") or []),"clothes":sum(len(v) for eq in (rec.get("personEquipmentsMale") or {},rec.get("personEquipmentsFemale") or {}) if isinstance(eq,dict) for v in eq.values() if isinstance(v,list)),"friends":len(rec.get("FriendsID") or []),"maps":_maps if _maps_ok else None,"bodykit":sum(1 for c in cars if isinstance(c,dict) and c.get("bodyKitMeshMods")) if _cars_ok else None,"services":[
             ["All Cars Unlocked","All standard and premium cars are unlocked",len(cars)>=210 if _cars_ok else None],
             ["W16 Engine","W16 engine for all cars",fv(32)],["Unlimited Fuel","Fuel never runs out",fv(3)],
             ["Disable Damage","Vehicles do not take damage",fv(34)],["Colored Smoke","Colored smoke from wheels",fv(33)],
             ["All Horns","All premium horns",all(fv(i) for i in range(27,32))],
             ["All Houses","All houses on the map",all(iv(i) for i in (8,110,111,112))],
             ["Police Lights","Police lights for all cars",bool(rec.get("boughtPoliceLights"))],
             ["Police Sirens","Police siren sounds",bool(rec.get("boughtPoliceSirens"))],
             ["Animations","All animations unlocked",len(rec.get("animations") or [])>=301],
             ["Wheels","All wheels unlocked",len(rec.get("favouriteWheels") or [])>=148],
             ["All Levels","All levels completed",len(rec.get("LevelsDoneTime") or [])>=110]]}
            return jsonify({"ok":True,"message":msg,"details":details})
        if action == "garage_check":
            _ge,_gp=(str(value).split(":",1) if value and ":" in str(value) else (sess["email"],sess["password"]))
            from cpm1_clone import garage_report
            _gr=garage_report(_ge.strip(),_gp)
            return jsonify(_gr)
        if action == "garage_compare":
            _v=value if isinstance(value,dict) else {}
            def _cred2(x):
                x=str(x or "").strip(); return x.split(":",1) if ":" in x else (None,None)
            _ae,_ap=_cred2(_v.get("a")); _be,_bp=_cred2(_v.get("b"))
            if not _ae or not _be:
                return jsonify({"ok":False,"message":"Enter both accounts email:password"})
            from cpm1_clone import garage_report
            _ra=garage_report(_ae.strip(),_ap); _rb=garage_report(_be.strip(),_bp)
            if not _ra.get("ok") or not _rb.get("ok"):
                return jsonify({"ok":False,"message":"Login failed for one account"})
            _ga,_gb=_ra["garage"],_rb["garage"]
            _ids_a={c["id"] for c in _ga["cars"]}; _ids_b={c["id"] for c in _gb["cars"]}
            return jsonify({"ok":True,"a":_ga,"b":_gb,"only_a":sorted(_ids_a-_ids_b),"only_b":sorted(_ids_b-_ids_a)})
        if action in ("missing_cars","unlock_missing"):
            _me,_mp=(str(value).split(":",1) if value and ":" in str(value) else (sess["email"],sess["password"]))
            from cpm1_clone import garage_report, unlock_cars_to_account
            _gr=garage_report(_me.strip(),_mp)
            if not _gr.get("ok"):
                return jsonify({"ok":False,"message":"Login failed"})
            _owned={c["id"] for c in _gr["garage"]["cars"]}
            with db() as _c: _known=_c.execute("SELECT id,name FROM car_ids ORDER BY id").fetchall()
            _missing=[{"id":r[0],"name":r[1]} for r in _known if r[0] not in _owned]
            if action=="missing_cars":
                return jsonify({"ok":True,"owned":len(_owned),"known":len(_known),"missing":_missing})
            if not _missing:
                return jsonify({"ok":True,"message":"No missing cars"})
            def work_missing(_e=_me.strip(),_p=_mp,_ids=[m["id"] for m in _missing]):
                res=unlock_cars_to_account(_e,_p,car_ids=_ids)
                _send_tg(tg_id,"%s Unlock missing cars: %s"%("✅" if res.get("ok") else "❌",res.get("message","")))
            start_job("unlock_missing",work_missing)
            return jsonify({"ok":True,"message":"Unlocking %d missing cars — result on Telegram"%len(_missing)})
        if action in ("vinyl_backup","vinyl_restore"):
            _v=value if isinstance(value,dict) else {}
            _ve,_vp=(str(_v.get("cred") or "").split(":",1) if ":" in str(_v.get("cred") or "") else (sess["email"],sess["password"]))
            if action=="vinyl_backup":
                from cpm1_clone import get_car_vinyl
                return jsonify(get_car_vinyl(_ve.strip(),_vp,_v.get("car_id")))
            from cpm1_clone import restore_car_vinyl
            _res=restore_car_vinyl(_ve.strip(),_vp,_v.get("car_id"),_v.get("vinyl"),_v.get("window"))
            return jsonify(_res)
        if action == "style_same":
            _v=value if isinstance(value,dict) else {}
            _ve,_vp=(str(_v.get("cred") or "").split(":",1) if ":" in str(_v.get("cred") or "") else (sess["email"],sess["password"]))
            from cpm1_clone import transfer_car_style_same
            return jsonify(transfer_car_style_same(_ve.strip(),_vp,_v.get("from_car"),_v.get("to_car"),_v.get("parts")))
        if action == "flying_scan":
            _fe,_fp=(str(value).split(":",1) if value and ":" in str(value) else (sess["email"],sess["password"]))
            from cpm1_clone import flying_scan
            _r=flying_scan(_fe.strip(),_fp)
            try:
                import io as _io, json as _json
                _txt="🛡️ ANTI FLYING SCAN\nAccount: %s\nTotal cars: %s Suspects: %s\nMEDIANS %s\n"%(_fe.strip(),_r.get("total"),len(_r.get("suspects") or []),_json.dumps(_r.get("medians")))
                for _x in (_r.get("suspects") or []):
                    _txt+="Car %s: %s\nDUMP %s\n"%(_x.get("id"),", ".join(_x.get("hits") or []),_json.dumps(_x.get("dump")))
                bot.send_document(int(tg_id),_io.BytesIO(_txt.encode()),caption="🛡️ Anti Flying Scan")
            except Exception: pass
            return jsonify(_r)
        if action in ("anti_flying","anti_flying_bulk"):
            from cpm1_clone import anti_flying_fix
            if action=="anti_flying":
                _fe,_fp=(str(value).split(":",1) if value and ":" in str(value) else (sess["email"],sess["password"]))
                _r=anti_flying_fix(_fe.strip(),_fp)
                try:
                    import io as _io
                    _txt="🛡️ ANTI FLYING\nAccount: %s\nTotal cars: %s Extreme values: %s Decode errors: %s\nFixed: %d\nFailed: %d\nFixed cars: %s\nFailed cars: %s\n%s"%(_fe.strip(),_r.get("total"),_r.get("extreme_values"),_r.get("decode_errors"),len(_r.get("fixed") or []),len(_r.get("failed") or []),", ".join(str(x) for x in (_r.get("fixed") or [])) or "None",", ".join(str(x) for x in (_r.get("failed") or [])) or "None",_r.get("message") or "")
                    bot.send_document(int(tg_id),_io.BytesIO(_txt.encode()),caption="🛡️ Anti Flying")
                except Exception: pass
                return jsonify(_r)
            _lines=[x.strip() for x in str(value or "").replace("\\n","\n").splitlines() if ":" in x.strip()][:25]
            if not _lines:
                return jsonify({"ok":False,"message":"Paste accounts one per line email:password"})
            def work_af_bulk(_lines=_lines,_tg=tg_id):
                _out=[]
                for _ln in _lines:
                    _e,_p=_ln.split(":",1)
                    _r=anti_flying_fix(_e.strip(),_p)
                    _out.append("%s — Fixed: %d (%s) Failed: %d (%s) — %s"%(_e.strip(),len(_r.get("fixed") or []),", ".join(str(x) for x in (_r.get("fixed") or [])) or "None",len(_r.get("failed") or []),", ".join(str(x) for x in (_r.get("failed") or [])) or "None",_r.get("message")))
                try:
                    import io as _io
                    bot.send_document(int(_tg),_io.BytesIO(("🛡️ ANTI FLYING BULK\n"+chr(10).join(_out)).encode()),caption="🛡️ Anti Flying Bulk")
                except Exception:
                    _send_tg(_tg,"🛡️ Anti Flying Bulk\n"+chr(10).join(_out))
            start_job("anti_flying_bulk",work_af_bulk)
            return jsonify({"ok":True,"message":"Anti Flying Bulk started for %d accounts — result txt on Telegram"%len(_lines)})
        if action == "acc_email":
            new_email = str(value or "").strip()
            res = nuker.change_email(uid, new_email)
            if res.get("ok"):
                sess["email"] = res.get("email") or new_email
                if res.get("auth"):
                    sess["auth"] = res["auth"]
            return jsonify({"ok": bool(res.get("ok")), "message": res.get("message") or ("Email updated" if res.get("ok") else "Email change failed")})
        if action == "acc_pass":
            new_pass = str(value or "")
            res = nuker.change_password(uid, new_pass)
            if res.get("ok"):
                sess["password"] = new_pass
                if res.get("auth"):
                    sess["auth"] = res["auth"]
            return jsonify({"ok": bool(res.get("ok")), "message": res.get("message") or ("Password updated" if res.get("ok") else "Password change failed")})
        if action == "veh_siren":
            email, password = sess["email"], sess["password"]
            def work_siren():
                from siren_mod import unlock_siren
                res = unlock_siren(email, password, car_id=None)
                _send_tg(tg_id, "%s Siren all: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("siren_all", work_siren)
            return jsonify({"ok": True, "message": "Siren job started — close app OK, result on Telegram"})
        if action == "veh_siren_one":
            email, password = sess["email"], sess["password"]
            cid = int(value) if value is not None else None
            def work_siren1():
                from siren_mod import unlock_siren
                res = unlock_siren(email, password, car_id=cid)
                _send_tg(tg_id, "%s Siren one: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("siren_one", work_siren1)
            return jsonify({"ok": True, "message": "Siren job started — close app OK, result on Telegram"})
        if action == "plate_inject":
            email, password = sess["email"], sess["password"]
            def work_plates():
                from plate_mod import inject_plates
                res = inject_plates(email, password, merge=True)
                _send_tg(tg_id, "%s Plates: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("plates", work_plates)
            return jsonify({"ok": True, "message": "Plate inject started — close app OK, result on Telegram"})
        if action == "plate_studio":
            data = value if isinstance(value, dict) else {}
            _presets = {"Pickle", "Anime Girl", "Ninja", "Cat", "Red Dragon", "Skull", "Race Car", "Anime Boy"}
            if not is_owner(tg_id) and str(data.get("preset") or "") not in _presets:
                return jsonify({"ok": False, "message": "Pick a preset design — custom upload is owner-only"})
            rects = data.get("rects") or []
            account = str(data.get("account") or "").strip()
            if account and ":" in account:
                email, password = account.split(":", 1)
                email, password = email.strip(), password.strip()
            elif account:
                return jsonify({"ok": False, "message": "Account must be email:password, or blank for logged-in account"})
            else:
                email, password = sess["email"], sess["password"]
            def _plate_backup(current):
                import io as _io, json as _json
                bio = _io.BytesIO(_json.dumps(current).encode())
                bio.name = "plates_backup.json"
                bot.send_document(int(tg_id), bio, caption="🖼️ Plate Studio backup — your plates before replacing 1-6")
            from plate_mod import plate_studio
            res = plate_studio(email, password, rects, backup_callback=_plate_backup)
            _send_tg(tg_id, "%s %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            return jsonify({"ok": bool(res.get("ok")), "message": res.get("message") or "Plate Studio failed"})
        if action == "plate_test":
            if not is_owner(tg_id):
                return jsonify({"ok": False, "message": "Plate Studio is in owner testing right now"})
            data = value if isinstance(value, dict) else {}
            account = str(data.get("account") or "").strip()
            if account and ":" in account:
                email, password = account.split(":", 1)
                email, password = email.strip(), password.strip()
            elif account:
                return jsonify({"ok": False, "message": "Account must be email:password, or blank for logged-in account"})
            else:
                email, password = sess["email"], sess["password"]
            def _plate_backup2(current):
                import io as _io, json as _json
                bio = _io.BytesIO(_json.dumps(current).encode())
                bio.name = "plates_backup.json"
                bot.send_document(int(tg_id), bio, caption="🖼️ Plate Studio backup — your plates before replacing 1-6")
            from plate_mod import plate_test_pattern
            res = plate_test_pattern(email, password, backup_callback=_plate_backup2)
            _send_tg(tg_id, "%s %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            return jsonify({"ok": bool(res.get("ok")), "message": res.get("message") or "Plate test failed"})
        if action == "veh_all":
            email, password = sess["email"], sess["password"]
            def work_all():
                from cpm1_clone import unlock_all_cars
                res = unlock_all_cars(email, password)
                _send_tg(tg_id, "%s Unlock all cars: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("veh_all", work_all)
            return jsonify({"ok": True, "message": "Unlock all cars started — result on Telegram"})
        if action == "veh_one":
            email, password = sess["email"], sess["password"]
            if value is None or str(value).strip() == "":
                return jsonify({"ok": False, "error": "Car ID required"})
            try:
                cid = int(value)
            except Exception:
                return jsonify({"ok": False, "error": "Invalid car ID"})
            def work_one():
                from cpm1_clone import unlock_one_car
                res = unlock_one_car(email, password, cid)
                _send_tg(tg_id, "%s Unlock car %s: %s" % ("✅" if res.get("ok") else "❌", cid, res.get("message", "")))
            start_job("veh_one", work_one)
            return jsonify({"ok": True, "message": "Unlock car %s started — result on Telegram" % cid})
        if action == "veh_w124":
            email, password = sess["email"], sess["password"]
            def work_w124():
                from cpm1_clone import unlock_one_car
                last = None
                for cid in (106, 61, 107, 108):
                    last = unlock_one_car(email, password, cid)
                    if last.get("ok"):
                        break
                res = last or {"ok": False, "message": "W124 not on source"}
                _send_tg(tg_id, "%s W124: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("veh_w124", work_w124)
            return jsonify({"ok": True, "message": "W124 unlock started — result on Telegram"})
        if action == "veh_camry":
            email, password = sess["email"], sess["password"]
            def work_camry():
                from cpm1_clone import unlock_one_car
                last = None
                for cid in (120, 121, 122):
                    last = unlock_one_car(email, password, cid)
                    if last.get("ok"):
                        break
                res = last or {"ok": False, "message": "Camry not on source"}
                _send_tg(tg_id, "%s Camry: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("veh_camry", work_camry)
            return jsonify({"ok": True, "message": "Camry unlock started — result on Telegram"})

        if action == "vinyl_one":
            parsed, perr = _parse_clone_inputs(value, sess["email"], sess["password"], need_cid=True)
            if perr:
                return jsonify({"ok": False, "error": perr})
            def work_v1():
                from cpm1_clone import copy_car_vinyl_single
                res = copy_car_vinyl_single(parsed["se"], parsed["spa"], parsed["te"], parsed["tpa"], parsed["cid"])
                _send_tg(tg_id, "%s Vinyl single: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("vinyl_one", work_v1)
            return jsonify({"ok": True, "message": "Vinyl single started — result on Telegram"})
        if action == "vinyl_all":
            parsed, perr = _parse_clone_inputs(value, sess["email"], sess["password"], need_cid=False)
            if perr:
                return jsonify({"ok": False, "error": perr})
            def work_va():
                from cpm1_clone import copy_car_vinyl_all
                res = copy_car_vinyl_all(parsed["se"], parsed["spa"], parsed["te"], parsed["tpa"])
                _send_tg(tg_id, "%s Vinyl all: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("vinyl_all", work_va)
            return jsonify({"ok": True, "message": "Vinyl all cars started — result on Telegram"})
        if action in ("vinyl_any", "vinyl_same", "vinyl_same_all"):
            _v = value if isinstance(value, dict) else {}
            def _cred(x):
                x = str(x or "").strip()
                return x.split(":", 1) if ":" in x else (None, None)
            _se, _spa = _cred(_v.get("src"))
            _te, _tpa = _cred(_v.get("tgt"))
            _from = str(_v.get("from_id") or "").strip(); _to = str(_v.get("to_id") or "").strip()
            if not _se or not _spa or not _from.isdigit():
                return jsonify({"ok": False, "error": "Enter account email:password and From Car ID"})
            if action == "vinyl_any" and (not _te or not _tpa or not _to.isdigit()):
                return jsonify({"ok": False, "error": "Enter target email:password and To Car ID"})
            if action == "vinyl_same" and not _to.isdigit():
                return jsonify({"ok": False, "error": "Enter To Car ID"})
            def work_vinyl_new(_a=action, _se=_se, _spa=_spa, _te=_te, _tpa=_tpa, _from=_from, _to=_to):
                if _a == "vinyl_any":
                    from cpm1_clone import copy_car_vinyl_single
                    res = copy_car_vinyl_single(_se, _spa, _te, _tpa, _from, to_car_id=_to)
                    label = "Vinyl any ID"
                elif _a == "vinyl_same":
                    from cpm1_clone import copy_car_vinyl_same
                    res = copy_car_vinyl_same(_se, _spa, _from, _to)
                    label = "Vinyl same account"
                else:
                    from cpm1_clone import copy_car_vinyl_same_all
                    res = copy_car_vinyl_same_all(_se, _spa, _from)
                    label = "Vinyl same account all cars"
                _send_tg(tg_id, "%s %s: %s" % ("✅" if res.get("ok") else "❌", label, res.get("message", "")))
            start_job(action, work_vinyl_new)
            return jsonify({"ok": True, "message": "Vinyl transfer started — result on Telegram"})
        if action == "car_one":
            parsed, perr = _parse_clone_inputs(value, sess["email"], sess["password"], need_cid=True)
            if perr:
                return jsonify({"ok": False, "error": perr})
            def work_c1():
                from cpm1_clone import clone_single_car
                res = clone_single_car(parsed["se"], parsed["spa"], parsed["te"], parsed["tpa"], parsed["cid"])
                _send_tg(tg_id, "%s Clone car: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("car_one", work_c1)
            return jsonify({"ok": True, "message": "Clone single car started — result on Telegram"})
        if action == "car_all":
            parsed, perr = _parse_clone_inputs(value, sess["email"], sess["password"], need_cid=False)
            if perr:
                return jsonify({"ok": False, "error": perr})
            def work_ca():
                from cpm1_clone import clone_all_cars
                res = clone_all_cars(parsed["se"], parsed["spa"], parsed["te"], parsed["tpa"])
                _send_tg(tg_id, "%s Clone cars: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("car_all", work_ca)
            return jsonify({"ok": True, "message": "Clone all cars started — result on Telegram"})
        if action == "plate_copy":
            parsed, perr = _parse_clone_inputs(value, sess["email"], sess["password"], need_cid=False)
            if perr:
                return jsonify({"ok": False, "error": perr})
            def work_pc():
                from cpm1_clone import copy_plates_from_account
                res = copy_plates_from_account(parsed["se"], parsed["spa"], parsed["te"], parsed["tpa"])
                _send_tg(tg_id, "%s Copy plates: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("plate_copy", work_pc)
            return jsonify({"ok": True, "message": "Copy plates started — result on Telegram"})

        if action == "bulk_change":
            opts=value if isinstance(value,dict) else {"accounts":value}
            raw=str(opts.get("accounts") or opts.get("value") or "")
            lines=[x.strip() for x in raw.splitlines() if x.strip()][:25]
            new_password=str(opts.get("new_password") or "")
            email_prefix=str(opts.get("email_prefix") or "ImAPickle").strip()
            if not lines or any(":" not in x for x in lines):
                return jsonify({"ok":False,"error":"Enter accounts one per line as email:password."})
            if not __import__("re").fullmatch(r"[A-Za-z0-9._-]{1,24}",email_prefix):
                return jsonify({"ok":False,"error":"Email prefix must be 1–24 letters, numbers, dots, underscores or hyphens."})
            def work_bc():
                import random,string
                out=[]; okc=0
                for line in lines:
                    email,pw=line.split(":",1); email=email.strip(); pw=pw.strip()
                    try:
                        lr=nuker.login(email,pw)
                        if not isinstance(lr,dict) or not lr.get("ok"):
                            out.append(line+" | FAILED login"); continue
                        nuker.save_token(tg_id,lr["auth"],email,pw,lr.get("refresh_token",""),lr.get("firebase_uid",""))
                        ne=email_prefix+"".join(random.choices(string.ascii_letters+string.digits,k=6))+"@gmail.com"
                        npw=new_password or "".join(random.choices(string.ascii_letters+string.digits,k=12))
                        er=nuker.change_email(tg_id,ne)
                        if not isinstance(er,dict) or not er.get("ok"):
                            out.append(line+" | FAILED email"); continue
                        pr=nuker.change_password(tg_id,npw)
                        if not isinstance(pr,dict) or not pr.get("ok"):
                            out.append(ne+":"+pw+" | FAILED password"); continue
                        out.append(ne+":"+npw); okc+=1
                    except Exception as exc:
                        out.append(line+" | FAILED: "+str(exc)[:100])
                bio=__import__("io").BytesIO(("\n".join(out)).encode()); bio.name="changed_accounts.txt"
                bot.send_document(int(tg_id),bio,caption="✅ Changed %d of %d accounts"% (okc,len(lines)))
            start_job("bulk_change", work_bc)
            return jsonify({"ok": True, "message": "Bulk changer started — result file will be sent to Telegram"})
        if action == "map_preset_inject":
            preset = str((value or {}).get("preset") or "").strip()
            target = str((value or {}).get("target") or "").strip()
            if preset not in ("House 1", "House 2", "House 3") or ":" not in target:
                return jsonify({"ok": False, "error": "Choose a House preset and enter target email:password"})
            with db() as c:
                source_row = c.execute("SELECT email,password FROM map_presets WHERE preset=?", (preset,)).fetchone()
            if not source_row:
                return jsonify({"ok": False, "error": preset + " is not configured in Overseer yet"})
            source_pair = (source_row["email"], source_row["password"])
            te, tpa = target.split(":", 1)
            def work_preset_map():
                from cpm1_clone import copy_map_from_account
                res = copy_map_from_account(source_pair[0], source_pair[1], te.strip(), tpa)
                _send_tg(tg_id, "%s %s: %s" % ("OK" if res.get("ok") else "FAILED", preset, res.get("message", "Map injection failed")))
            start_job("map_preset_" + preset.lower().replace(" ", "_"), work_preset_map)
            return jsonify({"ok": True, "message": preset + " injection started — result will arrive on Telegram"})
        if action == "map_copy":
            parsed, perr = _parse_clone_inputs(value, sess["email"], sess["password"], need_cid=False)
            if perr:
                return jsonify({"ok": False, "error": perr})
            def work_mc():
                from cpm1_clone import copy_map_from_account
                res = copy_map_from_account(parsed["se"], parsed["spa"], parsed["te"], parsed["tpa"])
                _send_tg(tg_id, "%s Copy map: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("map_copy", work_mc)
            return jsonify({"ok": True, "message": "Copy map started — result on Telegram"})
        if action in ("bump_front", "bump_rear", "bump_both", "bump_front_all", "bump_rear_all", "bump_both_all"):
            email, password = sess["email"], sess["password"]
            if "both" in action:
                front = rear = True
            elif "front" in action:
                front, rear = True, False
            elif "rear" in action:
                front, rear = False, True
            else:
                front = rear = True
            all_cars = action.endswith("_all")
            cid = str(value or "").strip()
            if not all_cars:
                if not cid or not cid.isdigit():
                    return jsonify({"ok": False, "error": "Car ID required for single bumper remove"})
            def work_bump(front=front, rear=rear, all_cars=all_cars, cid=cid):
                from cpm1_clone import remove_bumper_one, remove_bumper_all
                if all_cars:
                    res = remove_bumper_all(email, password, front=front, rear=rear)
                else:
                    res = remove_bumper_one(email, password, cid, front=front, rear=rear)
                _send_tg(tg_id, "%s Bumper: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("bumper", work_bump)
            return jsonify({"ok": True, "message": "Bumper remover started — result on Telegram"})

        if action in ("unl_clothes", "unl_all"):
            task_name = "clothes_unlock" if action == "unl_clothes" else "unlock_all"
            email, password = sess.get("email"), sess.get("password")
            def work_unlock():
                try:
                    if email and password:
                        lr = nuker.login(email, password)
                        if lr.get("ok"):
                            nuker.save_token(
                                uid, lr["auth"], email, password,
                                lr.get("refresh_token", ""), lr.get("firebase_uid", ""),
                            )
                            nuker.load(uid, force=True)
                    if action == "unl_clothes":
                        res = nuker.unlock_all_clothes(uid)
                    else:
                        res = nuker.unlock_all_features(uid)
                    _send_tg(tg_id, "%s %s: %s" % (
                        "✅" if res.get("ok") else "❌",
                        "Clothes unlock" if action == "unl_clothes" else "All unlocks",
                        res.get("message", "Done"),
                    ))
                except Exception as exc:
                    _send_tg(tg_id, "❌ %s failed: %s" % (
                        "Clothes unlock" if action == "unl_clothes" else "All unlocks",
                        str(exc)[:180],
                    ))
                    raise
            start_job(task_name, work_unlock)
            return jsonify({"ok": True, "message": "Unlock started — result will be sent in Telegram"})
        fn = mapping.get(action)
        if not fn:
            return jsonify({"ok": False, "error": "unknown_action"})
        res = fn()
        ok = bool(res.get("ok")) if isinstance(res, dict) else True
        msg = (res.get("message") if isinstance(res, dict) else None) or ("OK" if ok else "Failed")
        return jsonify({"ok": ok, "message": msg,
                        "diagnostics": res.get("diagnostics") if isinstance(res, dict) else None})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:150]})


@flask_app.after_request
def _failure_dm_hook(resp):
    try:
        if request.path in ("/api/action","/api/bulk_clone","/api/clone","/api/generate_design","/api/copy_friends") and bot and OWNER_ID:
            data=resp.get_json(silent=True) or {}
            if data.get("ok") is False:
                body=request.get_json(silent=True) or {}
                tg_id,_=resolve_tg(body)
                if tg_id and str(tg_id)!=str(OWNER_ID):
                    what=body.get("action") or request.path
                    why=str(data.get("message") or data.get("error") or "Failed")[:400]
                    if why not in ("subscription_required","login_required","telegram_required"):
                        bot.send_message(int(OWNER_ID),"❌ <b>Failed</b>\nUser ID: <code>%s</code>\nButton: %s\n%s"%(tg_id,what,why),parse_mode="HTML")
    except Exception:
        pass
    return resp

def _send_tg(tg_id, text):
    text=_strip_diag(text); _orig=str(text)
    if not bot:
        return
    try:
        text = str(text)
        while text:
            bot.send_message(int(tg_id), text[:3500], parse_mode="HTML")
            text = text[3500:]
    except Exception as e:
        print("send_tg", e)
    try:
        if OWNER_ID and str(tg_id)!=str(OWNER_ID) and _orig.startswith("❌") and "Clone finished" not in _orig:
            bot.send_message(int(OWNER_ID),"❌ <b>Feature failed</b>\nUser ID: <code>%s</code>\n%s"%(tg_id,_orig[:500]),parse_mode="HTML")
    except Exception: pass


@flask_app.route("/api/job/<job_id>")
def api_job_status(job_id):
    j = job_get(job_id)
    if not j:
        return jsonify({"ok": False, "error": "job_not_found"}), 404
    try:
        pct = int(float(j.get("percent") or 0))
    except Exception:
        pct = 0
    done = j.get("done")
    total = j.get("total")
    if (not pct) and done is not None and total:
        try:
            pct = int(100 * int(done) / max(1, int(total)))
        except Exception:
            pass
    pct = max(0, min(100, pct))
    return jsonify({
        "ok": True,
        "id": j.get("id"),
        "name": j.get("name"),
        "status": j.get("status"),
        "percent": pct,
        "done": done,
        "total": total,
        "message": j.get("message") or "",
        "error": j.get("error"),
        "result": j.get("result"),
        "queue_position": ([x.get("id") for x in sorted(_jobs.values(),key=lambda x:x.get("created_at") or 0) if x.get("status") in ("running","queued")].index(job_id)+1) if j.get("status") in ("running","queued") and job_id in [x.get("id") for x in _jobs.values() if x.get("status") in ("running","queued")] else 0,
    })


@flask_app.route("/api/plans", methods=["GET", "POST"])
def api_plans():
    plans = [
        {
            "key": k,
            "label": v["label"],
            "days": v["days"],
            "payments_enabled": PAYMENTS_ENABLED,
        }
        for k, v in PLANS.items()
    ]
    return jsonify({
        "ok": True,
        "plans": plans,
        "payments_enabled": PAYMENTS_ENABLED,
        "stars_enabled": STARS_ENABLED,
        "payment": None,
    })


@flask_app.route("/api/select_plan", methods=["POST"])
def api_select_plan():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "Open from Telegram"}), 401
    plan = (body.get("plan") or "").strip()
    if plan not in PLANS:
        return jsonify({"ok": False, "error": "Invalid plan"})
    p = PLANS[plan]
    rid,created=create_sub_request(tg_id,"",plan)
    if created: notify_sub_request(rid,tg_id,"",plan)
    return jsonify({"ok": True,"message": "Request sent to overseer for %s."%p["label"],"plan":plan,"request_id":rid})


@flask_app.route("/api/clone", methods=["POST"])
def api_clone():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
    if blocked_reason(tg_id): return jsonify({"ok":False,"error":blocked_reason(tg_id),"message":"🛠️ CPM1 Big Boy Pickle Bot is in maintenance. We will be back soon. Thank you for your patience." if blocked_reason(tg_id)=="maintenance" else "You are banned"}),403
    if not require_sub(tg_id):
        return jsonify({"ok": False, "error": "subscription_required"}), 403
    cd = clone_cooldown_remaining(tg_id)
    if cd > 0:
        return jsonify({
            "ok": False,
            "error": "cooldown",
            "message": "Clone cooldown: wait %d min %d sec" % (cd // 60, cd % 60),
        }), 429
    src_email, src_pass = (body.get("src_email") or "").strip(), body.get("src_pass") or ""
    tgt_email, tgt_pass = (body.get("tgt_email") or "").strip(), body.get("tgt_pass") or ""
    if not all([src_email, src_pass, tgt_email, tgt_pass]):
        return jsonify({"ok": False, "error": "need source and target email:pass"})

    if not is_owner(tg_id) and sum(1 for j in list(_jobs.values()) if j.get("status")=="running")>=2:
        return jsonify({"ok":False,"error":"queue_full","message":"Queue full — try again soon"}),429
    jid = _new_job_id()

    def work():
        started=time.time()
        def on_progress(pct, msg):
            job_set(jid, percent=int(pct), message=str(msg), status="running")

        try:
            from cpm1_clone import web_clone_account
            res = web_clone_account(src_email, src_pass, tgt_email, tgt_pass, progress_cb=on_progress)
            job_set(
                jid,
                status="done" if res.get("ok") else "error",
                percent=100,
                message=res.get("message", "Done"),
                result=res,
            )
            _send_tg(tg_id, "%s <b>Clone finished</b>\n<code>%s</code> → <code>%s:%s</code>\n%s" % (
                "✅" if res.get("ok") else "❌", src_email, tgt_email, tgt_pass, res.get("message", "")))
        except Exception as e:
            job_set(jid, status="error", percent=100, message=str(e)[:200], error=str(e)[:200])
            _send_tg(tg_id, "❌ Clone error: %s" % str(e)[:200])

    set_last_clone(tg_id)
    start_job("clone", work, job_id=jid)
    _send_tg(tg_id, "⏳ Clone started on server.\nYou can close the Mini App — result will still be sent here.")
    return jsonify({"ok": True, "job_id": jid, "message": "Clone started"})



@flask_app.route("/api/copy_friends", methods=["POST"])
def api_copy_friends():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
    if blocked_reason(tg_id):
        return jsonify({"ok": False, "error": blocked_reason(tg_id)}), 403
    if not require_sub(tg_id):
        return jsonify({"ok": False, "error": "subscription_required"}), 403
    src_email = str(body.get("src_email") or "").strip()
    src_pass = str(body.get("src_pass") or "")
    targets = body.get("targets") or []
    if not src_email or not src_pass or not isinstance(targets, list) or not targets:
        return jsonify({"ok": False, "error": "Enter source credentials and at least one target account."}), 400
    if len(targets) > 25:
        return jsonify({"ok": False, "error": "Maximum 25 target accounts per batch."}), 400
    clean_targets = []
    for item in targets:
        if not isinstance(item, dict):
            return jsonify({"ok": False, "error": "Targets must contain email and password."}), 400
        email, password = str(item.get("email") or "").strip(), str(item.get("password") or "")
        if not email or not password:
            return jsonify({"ok": False, "error": "Every target needs an email and password."}), 400
        clean_targets.append((email, password))
    jid = _new_job_id()
    job_set(jid, id=jid, name="copy_friends", status="running", percent=0,
            message="Preparing friends copy…", total=len(clean_targets), done=0, result=None)
    def work():
        try:
            from cpm1_clone import copy_friends_from_account
            successes, friends_copied, failures = 0, 0, []
            for index, (email, password) in enumerate(clean_targets, 1):
                def progress(pct, msg, idx=index):
                    overall = int(((idx - 1) + max(0, min(100, int(pct))) / 100) * 100 / len(clean_targets))
                    job_set(jid, status="running", percent=overall, done=idx-1,
                            total=len(clean_targets), message="Target %d/%d: %s" % (idx, len(clean_targets), msg))
                result = copy_friends_from_account(src_email, src_pass, email, password, progress_cb=progress)
                if result.get("ok"):
                    successes += 1
                    friends_copied += int(result.get("friends") or 0)
                else:
                    failures.append("%s: %s" % (email, result.get("message") or "failed"))
                job_set(jid, status="running", done=index, total=len(clean_targets),
                        percent=int(index * 100 / len(clean_targets)),
                        message="Processed %d/%d · %d successful" % (index, len(clean_targets), successes))
            summary = "Friends list copy finished · %d friends successfully copied · %d/%d target accounts successful" % (friends_copied, successes, len(clean_targets))
            if failures:
                summary += "\\nFailed: " + " | ".join(failures[:10])
            job_set(jid, status="done" if successes else "error", percent=100,
                    done=len(clean_targets), total=len(clean_targets), message=summary,
                    result={"success": successes, "failed": len(failures), "friends_copied": friends_copied, "errors": failures})
            _send_tg(tg_id, ("✅ " if successes else "❌ ") + summary.replace("\\n", "\\n"))
        except Exception as exc:
            job_set(jid, status="error", percent=100, message=str(exc)[:240], error=str(exc)[:240])
            _send_tg(tg_id, "❌ Friends copy error: " + str(exc)[:200])
    start_job("copy_friends", work, job_id=jid)
    return jsonify({"ok": True, "job_id": jid, "message": "Friends copy started"})

@flask_app.route("/api/orders",methods=["POST"])
def api_orders():
    body=request.get_json(silent=True) or {}; tg_id=body.get("tg_id")
    out=[]
    try:
        with db() as c: out=[dict(r) for r in c.execute("SELECT * FROM orders WHERE owner=? ORDER BY created_at DESC LIMIT 20",(tg_id,)).fetchall()]
    except Exception: pass
    for o in out:
        j=_jobs.get(o["id"])
        if j and j.get("status"): o["status"]=j["status"]
    out.sort(key=lambda x:x.get("created_at") or 0,reverse=True)
    return jsonify({"ok":True,"orders":out[:20]})
@flask_app.route("/api/job/<job_id>/download")
def api_job_download(job_id):
    j=job_get(job_id)
    _own=j.get("owner") if j else None
    if _own is None:
        try:
            with db() as c:
                _r=c.execute("SELECT owner FROM orders WHERE id=?",(job_id,)).fetchone(); _own=_r["owner"] if _r else None
        except Exception: pass
    if str(_own)!=str(request.args.get("tg_id")):
        return jsonify({"ok":False,"error":"not_found"}),404
    f=pathlib.Path(_DATA_DIR or ROOT)/"bulk_results"/("bulk_%s.txt"%job_id)
    if not f.is_file(): return jsonify({"ok":False,"error":"file_not_ready"}),404
    from flask import send_file
    return send_file(str(f),as_attachment=True,download_name="bulk_clone_%s.txt"%job_id[:6])
@flask_app.route("/api/job/<job_id>/stop",methods=["POST"])
def api_job_stop(job_id):
    _cancelled_jobs.add(job_id); job_set(job_id,status="stopping",message="Stopping — sending ready accounts")
    return jsonify({"ok":True,"message":"Stopping — sending ready accounts"})

@flask_app.route("/api/bulk_clone", methods=["POST"])
def api_bulk_clone():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
    if blocked_reason(tg_id): return jsonify({"ok":False,"error":blocked_reason(tg_id),"message":"🛠️ CPM1 Big Boy Pickle Bot is in maintenance. We will be back soon. Thank you for your patience." if blocked_reason(tg_id)=="maintenance" else "You are banned"}),403
    if not require_sub(tg_id):
        return jsonify({"ok": False, "error": "subscription_required"}), 403
    cd = clone_cooldown_remaining(tg_id)
    if cd > 0:
        return jsonify({
            "ok": False,
            "error": "cooldown",
            "message": "Clone cooldown: wait %d min %d sec" % (cd // 60, cd % 60),
        }), 429
    src_email, src_pass = (body.get("src_email") or "").strip(), body.get("src_pass") or ""
    email_prefix = str(body.get("email_prefix") or "ImAPickle").strip()
    new_password = str(body.get("new_password") or "")
    if not __import__("re").fullmatch(r"[A-Za-z0-9.]{1,24}", email_prefix):
        return jsonify({"ok": False, "error": "Prefix must be 1–24 letters, numbers, or dots."})
    if new_password and len(new_password) < 6:
        return jsonify({"ok": False, "error": "New password must be at least 6 characters."})
    try:
        count = int(body.get("count") or 1)
    except Exception:
        count = 1
    lim = clone_limit_for(tg_id)
    if lim <= 0:
        return jsonify({"ok": False, "error": "subscription_required"}), 403
    count = max(1, min(lim, count))
    if not src_email or not src_pass:
        return jsonify({"ok": False, "error": "need source email:pass"})

    jid = _new_job_id()

    def work():
        started=time.time()
        def on_progress(i, total, msg, pct=None):
            pass # stop handled between accounts, ready accounts still sent
            if pct is None:
                pct = int(100 * int(i) / max(1, int(total)))
            job_set(jid, percent=int(pct), message=str(msg), status="running", done=int(i), total=int(total), workers=max(1,min(10,count)))

        try:
            from cpm1_clone import web_bulk_clone
            _res_dir = pathlib.Path(_DATA_DIR or ROOT) / "bulk_results"; _res_dir.mkdir(parents=True, exist_ok=True)
            _res_file = _res_dir / ("bulk_%s.txt" % jid)
            def _save_ready(email, pw, ok):
                with open(_res_file, "a", encoding="utf-8") as fh:
                    fh.write("%s:%s:%s\n" % (email, pw, "OK" if ok else "NEEDS ATTENTION")); fh.flush()
            res = web_bulk_clone(src_email, src_pass, count, progress_cb=on_progress, workers=max(1,min(10,count)), max_limit=lim, cancel_cb=lambda: jid in _cancelled_jobs, account_cb=_save_ready, email_prefix=email_prefix, new_password=new_password)
            accounts = res.get("accounts") or []
            job_set(jid, status="done" if res.get("ok") else "error", percent=100,
                    message=res.get("message", "Done"), workers=res.get("workers") or min(10, count), result={"count": len(accounts), "complete": res.get("complete_n", 0), "failed": res.get("failed_n", 0)})
            account_rows=[]; ok_n=0
            for idx,item in enumerate(res.get("account_details") or [],1):
                creds=item.get("credentials","")
                if not creds or ":" not in creds: continue
                email,pw=creds.split(":",1); status="OK" if item.get("complete") else "NEEDS ATTENTION"
                if item.get("complete"): ok_n+=1
                account_rows.append("%02d | %s | %s | %s"%(len(account_rows)+1,email,pw,status))
            dur=int(time.time()-started)
            lines=["="*46,"  CPM BULK CLONE ACCOUNTS RESULT","="*46,
            "Order ID: #%d"%(int(jid[:6],16)%10000),
            "Date    : "+time.strftime("%Y-%m-%d %H:%M:%S"),
            "Duration: %dm %ds"%(dur//60,dur%60),
            "Source  : "+src_email,
            "Total   : %d"%count,
            "OK      : %d"%ok_n,
            "Bot     : cmp1 pickle tool",
            "Owner   : @Tallshort420",
            "="*46,"","FORMAT: INDEX | EMAIL | PASSWORD | STATUS","-"*46]+account_rows
            for _reason, _n in (res.get("failure_reasons") or {}).items():
                lines.append("Failed: %s x%d" % (_reason, _n))
            bio = io.BytesIO("\n".join(lines).encode("utf-8"))
            bio.name = "bulk_clone_%d.txt" % len(accounts)
            try:
                bot.send_document(int(tg_id), bio, caption=str(res.get("message") or ("Bulk clone · %d accounts" % len(accounts)))[:1024])
            except Exception as e:
                _send_tg(tg_id, "%s\n%s" % (res.get("message", "Done"), "\n".join(account_rows[:20])))
                print("bulk send", e)
            try:
                load_admins()
                for aid in ADMIN_IDS:
                    bot.send_message(aid,("✅ Bulk clone done" if ok_n>=count else "❌ Bulk clone failed")+"\nUser ID: <code>%s</code>\nCount: %d\nOK: %d\nSource: %s\n%s"%(tg_id,count,ok_n,src_email,str(res.get("message") or "")[:300]),parse_mode="HTML")
            except Exception: pass
        except Exception as e:
            job_set(jid, status="error", percent=100, message=str(e)[:200], error=str(e)[:200])
            _send_tg(tg_id, "❌ Bulk clone error: %s" % str(e)[:200])

    log_clone(tg_id,"bulk",count); set_last_clone(tg_id)
    job_set(jid, owner=int(tg_id), count=count, source=src_email, created_at=time.time())
    try:
        with db() as c: c.execute("INSERT OR REPLACE INTO orders VALUES(?,?,?,?,?,?)",(jid,int(tg_id),count,src_email,"running",time.time())); c.commit()
    except Exception: pass
    start_job("bulk_clone", work, job_id=jid)
    if bot:
        load_admins(); kb=types.InlineKeyboardMarkup(); kb.add(types.InlineKeyboardButton("🛑 Cancel Bulk Clone",callback_data="canceljob_%s"%jid))
        for aid in ADMIN_IDS:
            try: bot.send_message(aid,"🚀 Bulk clone started\nUser ID: <code>%s</code>\nCount: %d\nSource: %s"%(tg_id,count,src_email),reply_markup=kb,parse_mode="HTML")
            except Exception: pass
    _q=sum(1 for j in list(_jobs.values()) if j.get("status") in ("running","queued")); _send_tg(tg_id, (("⏳ Bulk clone (%d) queued #%d.\n" % (count,_q)) if _q>1 else ("⏳ Bulk clone (%d) running on server.\n" % count)) + "You can close the Mini App — file will still be sent here when done.")
    return jsonify({"ok": True, "job_id": jid, "message": "Bulk clone started", "count": count})


@flask_app.route("/api/car_ids",methods=["GET","POST"])
def api_car_ids():
    with db() as c: rows=c.execute("SELECT * FROM car_ids ORDER BY id").fetchall()
    return jsonify({"ok":True,"cars":[dict(r) for r in rows]})
@flask_app.route("/api/design_sources",methods=["GET","POST"])
def api_design_sources():
    with db() as c: rows=c.execute("SELECT id,name,category,description,image_url FROM design_sources WHERE active=1 ORDER BY id").fetchall()
    out=[]
    for r in rows:
        d=dict(r)
        if str(d.get("image_url") or "").startswith("tgfile:"): d["image_url"]="/api/design_image/%d"%d["id"]
        out.append(d)
    return jsonify({"ok":True,"sources":out})

@flask_app.route("/api/design_image/<int:sid>")
def api_design_image(sid):
    with db() as c: r=c.execute("SELECT image_url FROM design_sources WHERE id=?",(sid,)).fetchone()
    if not r or not str(r["image_url"] or "").startswith("tgfile:"): return "not found",404
    try:
        f=bot.get_file(r["image_url"][7:]); data=bot.download_file(f.file_path)
        return flask_app.response_class(data,mimetype="image/jpeg")
    except Exception: return "error",500

@flask_app.route("/api/generate_design",methods=["POST"])
def api_generate_design():
    body=request.get_json(silent=True) or {}; tg_id,_=resolve_tg(body)
    if not tg_id: return jsonify({"ok":False,"error":"telegram_required"}),401
    if blocked_reason(tg_id): return jsonify({"ok":False,"error":blocked_reason(tg_id)}),403
    if not require_sub(tg_id): return jsonify({"ok":False,"error":"subscription_required"}),403
    cd=gen_cooldown_remaining(tg_id)
    if cd>0: return jsonify({"ok":False,"error":"cooldown","cooldown_seconds":cd,"message":"Generator cooldown: wait %d min %d sec"%(cd//60,cd%60)}),429
    with db() as c: src=c.execute("SELECT * FROM design_sources WHERE id=? AND active=1",(body.get("source_id"),)).fetchone()
    if not src: return jsonify({"ok":False,"error":"source_not_found"})
    jid=_new_job_id()
    def work():
        def on_progress(i,total,msg,pct=None):
            job_set(jid,percent=int(pct or 1),message=str(msg),status="running",done=int(i),total=1,workers=1)
        try:
            from cpm1_clone import web_bulk_clone
            res=web_bulk_clone(src["email"],src["password"],1,progress_cb=on_progress,workers=1,max_limit=1)
            accounts=res.get("accounts") or []
            job_set(jid,status="done" if res.get("ok") else "error",percent=100,message=res.get("message","Done"),workers=1)
            item=(res.get("account_details") or [{}])[0]
            _em,_pw=(item.get("credentials","").split(":",1)+[""])[:2]; _send_tg(tg_id,"✅ <b>Designed account generated</b>\nSource: %s (%s)\n<code>%s</code>\n<code>%s</code>\nStatus: %s"%(src["name"],src["id"],_em,_pw,"COMPLETE" if item.get("complete") else item.get("stage","NEEDS ATTENTION")))
        except Exception as e:
            job_set(jid,status="error",percent=100,message=str(e)[:200]); _send_tg(tg_id,"❌ Generate design error: %s"%str(e)[:200])
    log_clone(tg_id,"design",1); set_gen_cooldown(tg_id); _send_tg(tg_id,"⏳ Your designed account is being generated. I'll send the credentials here when it's ready."); start_job("generate_design",work,job_id=jid)
    return jsonify({"ok":True,"job_id":jid,"message":"Generating design account"})


def backup_all_bytes():
    data={}
    with db() as c:
        for t in ("users","admins","promo_codes","promo_redemptions","design_sources","map_presets","banned_users","settings","clone_history","sub_requests","car_ids","expiry_warned","clone_cooldown","orders"):
            try: data[t]=[dict(r) for r in c.execute("SELECT * FROM "+t).fetchall()]
            except Exception: data[t]=[]
    try:
        _rd=pathlib.Path(_DATA_DIR or ROOT)/"bulk_results"; data["bulk_results"]={f.name:f.read_text(encoding="utf-8",errors="ignore") for f in _rd.glob("bulk_*.txt")} if _rd.is_dir() else {}
    except Exception: data["bulk_results"]={}
    return json.dumps(data).encode()
def auto_backup_loop():
    while True:
        try:
            last=float(get_setting("last_auto_backup","0") or 0)
            if bot and OWNER_ID and time.time()-last>=86400:
                bio=io.BytesIO(backup_all_bytes()); bio.name="bot_backup_all.json"
                bot.send_document(int(OWNER_ID),bio,caption="Daily backup — restore: send back with caption restoreall")
                set_setting("last_auto_backup",str(int(time.time())))
        except Exception: pass
        time.sleep(3600)

def daily_stats_loop():
    while True:
        try:
            last=float(get_setting("last_daily_stats","0") or 0)
            if bot and OWNER_ID and time.time()-last>=86400:
                with db() as c:
                    users=c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
                    subs=c.execute("SELECT COUNT(*) n FROM users WHERE sub_expires>?",(time.time(),)).fetchone()["n"]
                bot.send_message(int(OWNER_ID),"📊 Daily stats\nUsers: %d\nActive subs: %d"%(users,subs))
                set_setting("last_daily_stats",str(int(time.time())))
        except Exception: pass
        time.sleep(3600)
def expiry_warning_loop():
    while True:
        try:
            if bot:
                now=time.time()
                with db() as c: rows=c.execute("SELECT tg_id,sub_expires FROM users WHERE sub_expires>? AND sub_expires<?",(now,now+3*86400)).fetchall()
                for r in rows:
                    days=1 if r["sub_expires"]-now<=86400 else 3
                    with db() as c:
                        if c.execute("SELECT 1 FROM expiry_warned WHERE tg_id=? AND sub_expires=? AND days=?",(r["tg_id"],r["sub_expires"],days)).fetchone(): continue
                        c.execute("INSERT INTO expiry_warned VALUES(?,?,?)",(r["tg_id"],r["sub_expires"],days)); c.commit()
                    try: bot.send_message(int(r["tg_id"]),"⚠️ Your subscription expires in about %d day(s). Send message to owner @Tallshort420 to renew."%days)
                    except Exception: pass
        except Exception: pass
        time.sleep(3600)
try: threading.Thread(target=expiry_warning_loop,daemon=True).start(); threading.Thread(target=auto_backup_loop,daemon=True).start(); threading.Thread(target=daily_stats_loop,daemon=True).start()
except Exception: pass

def _server_status_text():
    try: up=int(float(open("/proc/uptime").read().split()[0]))
    except Exception: up=0
    mem={}
    try:
        for line in open("/proc/meminfo"):
            k,v=line.split(":",1); mem[k]=int(v.split()[0])//1024
    except Exception: pass
    try:
        import shutil; du=shutil.disk_usage(str(ROOT)); disk="%d/%d GB" % ((du.total-du.free)//2**30, du.total//2**30)
    except Exception: disk="?"
    try: fds=len(os.listdir("/proc/self/fd"))
    except Exception: fds=0
    running=sum(1 for j in list(_jobs.values()) if j.get("status")=="running")
    queued=sum(1 for j in list(_jobs.values()) if j.get("status")=="queued")
    try: last_bk=int(float(get_setting("last_auto_backup","0") or 0))
    except Exception: last_bk=0
    bk=time.strftime("%Y-%m-%d %H:%M",time.localtime(last_bk)) if last_bk else "not yet"
    try:
        from cpm1_clone import SIGNUP_IPS,_signup_cooldown
        _now=time.time(); ip_lines="\n".join("IP %s: %s"%(ip,("cooldown %dm"%int((_signup_cooldown.get(ip,0)-_now)//60+1)) if _signup_cooldown.get(ip,0)>_now else "ready") for ip in SIGNUP_IPS) or "no SIGNUP_IPS"
    except Exception: ip_lines="?"
    cpu=open("/proc/loadavg").read().split()[0] if True else "?"; return ("🖥️ <b>SERVER STATUS</b>\nCPU load: "+cpu+"\nUptime: %dd %dh %dm\nRAM free: %d MB / %d MB\nDisk used: %s\nOpen files: %d\nThreads: %d\nJobs running: %d · queued: %d\nLast daily backup: %s\n%s"
            % (up//86400,(up%86400)//3600,(up%3600)//60,mem.get("MemAvailable",0),mem.get("MemTotal",0),disk,fds,threading.active_count(),running,queued,bk,ip_lines))

def start_text(user):
    if is_owner(user.id):
        sub = "👑 Owner · Unlimited (No cooldown · 5,000 limit)"
    elif is_admin(user.id):
        sub = "🛡️ Admin · Unlimited (30 min cooldown · 100 limit)"
    else:
        st = sub_status(user.id)
        if st.get("active"):
            sub = "✅ %s · %s" % (st.get("plan_label"), st.get("remaining"))
        else:
            sub = "🛠️ Maintenance — bot is under maintenance" if maintenance_on() else "❌ Not added yet (send your ID to admin)"
    return (
        "🚀 <b>CPM1 Big Boy Pickle Bot</b> 🥒\n"
        "━━━━━━━━━━━━━━━━\n"
        "👤 %s\n"
        "🆔 <code>%s</code>\n"
        "📱 @%s\n"
        "━━━━━━━━━━━━━━━━\n"
        "🛠️ Maintenance: %s\n📦 %s\n"
        "━━━━━━━━━━━━━━━━\n"
        "✨ <b>Your CPM command center is ready.</b>\n"
        "🚀 Open the Mini App to access your tools.\n"
        "💎 Choose a subscription to unlock premium access.\n"
        "📸 Payment receipts are sent directly to @Tallshort420."
    ) % (user.first_name or "User", user.id, user.username or "—", "ON" if maintenance_on() else "OFF", sub)


def webapp_kb(tg_id: int | None = None):
    kb = types.InlineKeyboardMarkup(row_width=1)
    url = (WEBAPP_URL or "").rstrip("/") + "/login"
    if url.startswith("http"):
        kb.add(types.InlineKeyboardButton("🚀 Open App", web_app=types.WebAppInfo(url=url)))
        if bot and tg_id is not None:
            try: bot.set_chat_menu_button(chat_id=tg_id, menu_button=types.MenuButtonWebApp(type="web_app", text="Open", web_app=types.WebAppInfo(url=url)))
            except Exception as e: print("menu button chat", e)
    if tg_id is not None and is_admin(tg_id):
        kb.row(
            types.InlineKeyboardButton("📊 My Status", callback_data="my_status"),
            types.InlineKeyboardButton("👑 Overseer Panel" if is_owner(tg_id) else "🛡️ Admin Panel", callback_data="ov_panel"),
        )
    else:
        kb.row(
            types.InlineKeyboardButton("📊 My Status", callback_data="my_status"),
            types.InlineKeyboardButton("💎 Request Subscription", callback_data="sub_plans"),
            types.InlineKeyboardButton("🎟️ Redeem Promo", callback_data="redeem_promo"),
        )
    kb.row(types.InlineKeyboardButton("💎 Plans & Prices", callback_data="plans_prices"))
    # Information button disabled for now (Marco, 2026-12-12)
    return kb


def plans_kb():
    kb = types.InlineKeyboardMarkup()
    for key, p in PLANS.items():
        kb.add(types.InlineKeyboardButton(
            "Request %s — %s" % (p["label"], p.get("price","")),
            callback_data="plan_%s" % key,
        ))
    kb.add(types.InlineKeyboardButton("Back", callback_data="back_start"))
    return kb


def plan_receipt_kb(plan_key):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("Back", callback_data="back_start"))
    return kb


def plan_pay_kb(plan_key):
    kb = types.InlineKeyboardMarkup(row_width=1)
    return kb


if bot:
    @bot.message_handler(commands=["help"])
    def cmd_help(message):
        text=("<b>📖 Commands</b>\n\n<b>Everyone</b>\n"
        "/start or /menu — open bot menu\n"
        "/help — this list\n"
        "/sub, /plans, /subscribe, /buy — subscription plans / request\n"
        "/redeem CODE — redeem promo code\n\n"
        "<b>Admin</b>\n"
        "/admin or /overseer — Overseer Panel\n"
        "/stats — bot stats\n"
        "/users or /list — user list\n"
        "/broadcast message — message all users\n"
        "/givesub ID 1day|3day|10day|30day|lifetime — give subscription\n"
        "/remsub ID — remove subscription\n"
        "/resetcd ID — reset clone cooldown\n"
        "/adddesign Name | Category | Description | email | password\n"
        "/deldesign ID — remove design source\n"
        "/exportdesigns — backup design sources txt\n"
        "/backupall — full backup (owner)\n"
        "/errors — error log (owner)\n"
        "/toggledesign ID — design on/off (owner)\n"
        "/designpic ID | image URL — design picture\n"
        "/delpromo CODE — disable promo code\n"
        "/backupall — full backup\n\n"
        "<b>Owner</b>\n"
        "/addadmin ID — add admin\n"
        "/remadmin ID or /deladmin ID — remove admin\n\n"
        "<b>Send to bot</b>\n"
        "Photo caption: designpic ID — set design picture\n"
        "Backup txt caption: restoredesigns — restore design sources\n"
        "Full backup caption: restoreall — restore everything")
        bot.reply_to(message,text,parse_mode="HTML")
    @bot.message_handler(commands=["start", "Start", "menu"])
    def cmd_start(message):
        try:
            u = message.from_user
            upsert_user(u.id, u.username or "", u.first_name or "", u.last_name or "")
            bot.send_message(message.chat.id, start_text(u), reply_markup=webapp_kb(u.id))
        except Exception as e:
            bot.reply_to(message, "cmp1 pickle tool · error: %s" % str(e)[:100])

    @bot.callback_query_handler(func=lambda c: c.data == "my_status")
    def cb_my_status(call):
        bot.answer_callback_query(call.id)
        uid = call.from_user.id
        st = sub_status(uid)
        if is_owner(uid):
            msg = "<b>Status</b>\nRole: <b>Owner</b>\nAccess: <b>Unlimited</b>\nCooldown: None · Limit: 1,000"
        elif is_admin(uid):
            msg = "<b>Status</b>\nRole: <b>Admin</b>\nAccess: <b>Unlimited</b>\nCooldown: 30 min · Limit: 500"
        elif st.get("active"):
            msg = "<b>Status</b>\nPlan: <b>%s</b>\nRemaining: <b>%s</b>\nExpires: %s\nCooldown: 45 min" % (
                st.get("plan_label"), st.get("remaining"), st.get("expires_str")
            )
        else:
            msg = "<b>Status</b>\nNo active access. Send your Telegram ID (<code>%s</code>) to admin." % uid
        try:
            bot.edit_message_text(msg, call.message.chat.id, call.message.message_id, reply_markup=webapp_kb(uid))
        except Exception:
            bot.send_message(call.message.chat.id, msg, reply_markup=webapp_kb(uid))

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("plan_"))
    def cb_plan(call):
        key = call.data.replace("plan_", "", 1)
        plan = PLANS.get(key)
        bot.answer_callback_query(call.id)
        if not plan:
            return
        rid,created=create_sub_request(call.from_user.id,call.from_user.username or "",key)
        if created: notify_sub_request(rid,call.from_user.id,call.from_user.username or "",key)
        text = "<b>Request sent: %s — %s</b>\n\nOwner will approve after payment." % (plan["label"], plan.get("price",""))
        try:
            bot.edit_message_text(
                text,
                call.message.chat.id,
                call.message.message_id,
                reply_markup=plan_receipt_kb(key),
                parse_mode="HTML",
            )
        except Exception:
            bot.send_message(call.message.chat.id, text, reply_markup=plan_receipt_kb(key), parse_mode="HTML")


    @bot.callback_query_handler(func=lambda c: c.data=="sub_plans")
    def cb_sub_plans(call):
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id,"<b>Request subscription</b>\nPick a plan:",reply_markup=plans_kb(),parse_mode="HTML")

    @bot.callback_query_handler(func=lambda c: c.data=="bot_info")
    def cb_bot_info(call):
        bot.answer_callback_query(call.id)
        kb=types.InlineKeyboardMarkup(); kb.add(types.InlineKeyboardButton("⬅️ Main Menu", callback_data="main_menu"))
        bot.send_message(call.message.chat.id,"👑 <b>CPM1 Big Boy Pickle Bot · FEATURES</b>\n━━━━━━━━━━━━━━━━\n\n👤 <b>Account:</b> Change Name, Change ID, Change Email, Change Password, Custom HEX Name/ID Studio, Account Checker, Refresh Account.\n\n💰 <b>Economy:</b> Money, Coins, Custom Money and Custom Coins.\n\n🛠️ <b>Unlocks:</b> Paid Engine, Paid Horns, No Damage, Infinite Fuel, Smoke, Animations, Wheels, Houses and Levels.\n\n🚗 <b>Vehicles:</b> Unlock all/single vehicles and supported vehicle customization tools.\n\n🔥 <b>Bulk Clone clones ALL bodykits</b> — including custom premium bodykit-editor kits, vinyls, paint, rims and window color.\n\n✨ <b>Exclusive:</b> Bulk Clone, Copy Map and Generate Account with Design.\n\n🔒 Features depend on subscription and account permissions.\n📩 Support: @Tallshort420",reply_markup=kb,parse_mode="HTML")
    @bot.callback_query_handler(func=lambda c: c.data=="main_menu")
    def cb_main_menu(call):
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id,start_text(call.from_user),reply_markup=webapp_kb(call.from_user.id),parse_mode="HTML")
    @bot.callback_query_handler(func=lambda c: c.data=="plans_prices")
    def cb_plans_prices(call):
        bot.answer_callback_query(call.id)
        kb=types.InlineKeyboardMarkup(); kb.add(types.InlineKeyboardButton("💬 Message Owner", url="https://t.me/Tallshort420"))
        bot.send_message(call.message.chat.id,"<b>Plans & Prices</b>\n" + "\n".join("· %s — %s" % (p["label"], p.get("price","")) for p in PLANS.values()) + "\n\n<b>Payment</b>\nVenmo: @Marco-Dillard-1\nPayPal.me: @MDillard241\n\nContact owner privately to pay with Stars, PayPal, or Venmo.",reply_markup=kb,parse_mode="HTML")
    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("subreq_"))
    def cb_subreq(call):
        if not is_admin(call.from_user.id):
            bot.answer_callback_query(call.id,"Admin only",show_alert=True); return
        parts=call.data.split("_"); rid=int(parts[1]); action=parts[2]
        with db() as c: row=c.execute("SELECT * FROM sub_requests WHERE id=?",(rid,)).fetchone()
        if not row or row["status"]!="pending":
            bot.answer_callback_query(call.id,"Already handled",show_alert=True); return
        if action=="custom":
            _ov_states[call.from_user.id]={"mode":"subreq_custom","rid":rid,"msg_id":call.message.message_id}
            bot.answer_callback_query(call.id); bot.send_message(call.message.chat.id,"Send time: 5h, 1d, 1mo, 1y, or lifetime:"); return
        bot.answer_callback_query(call.id)
        if action=="deny":
            with db() as c: c.execute("UPDATE sub_requests SET status='denied',decided_by=? WHERE id=?",(call.from_user.id,rid)); c.commit()
            bot.send_message(call.message.chat.id,"❌ Request #%d denied"%rid)
            try: bot.send_message(row["tg_id"],"❌ Subscription request denied.")
            except Exception: pass
            return
        days=int(action); upsert_user(row["tg_id"]); set_subscription_days(row["tg_id"],days)
        with db() as c: c.execute("UPDATE sub_requests SET status='approved',decided_by=?,granted_days=? WHERE id=?",(call.from_user.id,days,rid)); c.commit()
        bot.send_message(call.message.chat.id,"✅ Gave %d days to <code>%s</code>"%(days,row["tg_id"]),parse_mode="HTML")
        try: bot.send_message(row["tg_id"],"✅ Subscription approved: %g days"%days)
        except Exception: pass


    @bot.callback_query_handler(func=lambda c: c.data=="redeem_promo")
    def cb_redeem(call):
        bot.answer_callback_query(call.id); _promo_states[call.from_user.id]=True
        bot.send_message(call.message.chat.id,"🎟️ Send your promo code:")

    @bot.message_handler(commands=["adddesign"])
    def cmd_adddesign(message):
        if not is_admin(message.from_user.id): return
        raw=(message.text or "").split(" ",1)[1] if " " in (message.text or "") else ""
        parts=[x.strip() for x in raw.split("|")]
        if len(parts)!=5: bot.reply_to(message,"Usage: /adddesign Name | Category | Description | email | password"); return
        with db() as c: cur=c.execute("INSERT INTO design_sources (name,category,description,email,password,active,created_at) VALUES (?,?,?,?,?,1,?)",(*parts,time.time())); c.commit()
        bot.reply_to(message,"✅ Design source added #%d %s"%(cur.lastrowid,parts[0]))
    @bot.message_handler(content_types=["document"])
    def restore_designs_file(message):
        if not is_admin(message.from_user.id): return
        cap=(message.caption or "").lower()
        if "importcars" in cap:
            if not is_owner(message.from_user.id): return
            info=bot.get_file(message.document.file_id); raw=bot.download_file(info.file_path).decode("utf-8","ignore"); added=0
            with db() as c:
                for line in raw.splitlines():
                    parts=[x.strip() for x in line.replace(",","|").split("|")]
                    if len(parts)>=2 and parts[0].isdigit():
                        c.execute("INSERT OR REPLACE INTO car_ids VALUES(?,?,?,?,?)",(int(parts[0]),parts[1],parts[2] if len(parts)>2 else "",parts[3] if len(parts)>3 else "",parts[4] if len(parts)>4 else "")); added+=1
                c.commit()
            bot.reply_to(message,"✅ Imported %d car IDs"%added); return
        if "restoreall" in cap or (message.document.file_name or "").startswith("bot_backup_all"):
            if not is_owner(message.from_user.id): return
            info=bot.get_file(message.document.file_id); data=json.loads(bot.download_file(info.file_path).decode("utf-8","ignore"))
            with db() as c:
                for t,rows in data.items():
                    if t not in ("users","admins","promo_codes","promo_redemptions","design_sources","banned_users","settings","clone_history","sub_requests","car_ids","expiry_warned","clone_cooldown","orders"): continue
                    for r in rows:
                        cols=list(r.keys()); c.execute("INSERT OR REPLACE INTO %s (%s) VALUES (%s)"%(t,",".join(cols),",".join("?"*len(cols))),[r[k] for k in cols])
                c.commit()
            try:
                _rd=pathlib.Path(_DATA_DIR or ROOT)/"bulk_results"; _rd.mkdir(parents=True,exist_ok=True)
                for _n,_txt in (data.get("bulk_results") or {}).items():
                    if _n.startswith("bulk_") and _n.endswith(".txt"): (_rd/_n).write_text(str(_txt),encoding="utf-8")
            except Exception: pass
            load_admins(); bot.reply_to(message,"✅ Full backup restored"); return
        if "changebulk" in cap:
            info=bot.get_file(message.document.file_id); raw=bot.download_file(info.file_path).decode("utf-8","ignore")
            out=[]; okc=0
            for line in raw.splitlines():
                if ":" not in line: continue
                email,pw=line.strip().split(":",1)
                try:
                    lr=nuker.login(email.strip(),pw.strip())
                    if not lr.get("ok"): out.append(line.strip()+" | FAILED login"); continue
                    uid2=message.from_user.id
                    nuker.save_token(uid2,lr["auth"],email.strip(),pw.strip(),lr.get("refresh_token",""),lr.get("firebase_uid",""))
                    import random,string
                    ne="cpm1pickle"+"".join(random.choices(string.digits,k=7))+"@gmail.com"
                    npw="".join(random.choices(string.ascii_letters+string.digits,k=10))
                    r1=nuker.change_email(uid2,ne)
                    if not r1.get("ok"): out.append(line.strip()+" | FAILED email"); continue
                    r2=nuker.change_password(uid2,npw)
                    if not r2.get("ok"): out.append(ne+":"+pw.strip()+" | FAILED password"); continue
                    out.append(ne+":"+npw); okc+=1
                except Exception as e:
                    out.append(line.strip()+" | FAILED")
            bio=__import__("io").BytesIO(("\n".join(out)).encode()); bio.name="changed_accounts.txt"
            bot.send_document(message.chat.id,bio,caption="✅ Changed %d accounts"%okc); return
        if "restoredesigns" not in cap: return
        info=bot.get_file(message.document.file_id); raw=bot.download_file(info.file_path).decode("utf-8","ignore")
        added=0
        with db() as c:
            for line in raw.splitlines():
                parts=[x.strip() for x in line.split("|")]
                if len(parts)!=5: continue
                if c.execute("SELECT id FROM design_sources WHERE email=? AND name=?",(parts[3],parts[0])).fetchone(): continue
                c.execute("INSERT INTO design_sources (name,category,description,email,password,active,created_at) VALUES (?,?,?,?,?,1,?)",(*parts,time.time())); added+=1
            c.commit()
        bot.reply_to(message,"✅ Restored %d design sources"%added)
    @bot.message_handler(commands=["backupall"])
    def cmd_backupall(message):
        if not is_owner(message.from_user.id): return
        bio=io.BytesIO(backup_all_bytes()); bio.name="bot_backup_all.json"
        bot.send_document(message.chat.id,bio,caption="Full backup — keep private. Restore: send back with caption restoreall")
    @bot.message_handler(commands=["errors"])
    def cmd_errors(message):
        if not is_owner(message.from_user.id): return
        with db() as c: rows=c.execute("SELECT * FROM clone_history WHERE status LIKE '%error%' ORDER BY id DESC LIMIT 20").fetchall()
        bot.reply_to(message,"\n".join("%s %s %s"%(r["tg_id"],r["kind"],r["status"]) for r in rows) or "No errors logged")
    @bot.message_handler(commands=["toggledesign"])
    def cmd_toggledesign(message):
        if not is_owner(message.from_user.id): return
        parts=(message.text or "").split()
        if len(parts)<2 or not parts[1].isdigit(): bot.reply_to(message,"Usage: /toggledesign ID"); return
        with db() as c: c.execute("UPDATE design_sources SET active=1-active WHERE id=?",(parts[1],)); c.commit(); r=c.execute("SELECT active FROM design_sources WHERE id=?",(parts[1],)).fetchone()
        bot.reply_to(message,"Design %s %s"%(parts[1],"ON" if r and r[0] else "OFF"))
    @bot.message_handler(commands=["exportdesigns"])
    def cmd_exportdesigns(message):
        if not is_admin(message.from_user.id): return
        with db() as c: rows=c.execute("SELECT name,category,description,email,password FROM design_sources WHERE active=1 ORDER BY id").fetchall()
        bio=io.BytesIO("\n".join("%s | %s | %s | %s | %s"%tuple(r) for r in rows).encode()); bio.name="design_sources_backup.txt"
        bot.send_document(message.chat.id,bio,caption="Design sources backup — keep private. Restore: Overseer > Design Sources > Add Many.")
    @bot.message_handler(commands=["deldesign"])
    def cmd_deldesign(message):
        if not is_admin(message.from_user.id): return
        parts=(message.text or "").split()
        if len(parts)<2: bot.reply_to(message,"Usage: /deldesign ID"); return
        with db() as c: c.execute("UPDATE design_sources SET active=0 WHERE id=?",(parts[1],)); c.commit()
        bot.reply_to(message,"✅ Design source removed")

    @bot.message_handler(commands=["delpromo"])
    def cmd_delpromo(message):
        if not is_admin(message.from_user.id): return
        parts=(message.text or "").split()
        if len(parts)<2: bot.reply_to(message,"Usage: /delpromo CODE"); return
        with db() as c: c.execute("UPDATE promo_codes SET active=0 WHERE code=?",(parts[1].upper(),)); c.commit()
        bot.reply_to(message,"✅ Promo disabled")
    @bot.message_handler(commands=["redeem"])
    def cmd_redeem(message):
        parts=(message.text or "").split()
        if len(parts)<2: _promo_states[message.from_user.id]=True; bot.reply_to(message,"🎟️ Send your promo code:"); return
        ok,msg=redeem_promo(message.from_user.id,parts[1],message.from_user.username or ""); bot.reply_to(message,msg)
    @bot.message_handler(func=lambda m: bool(m.from_user and m.from_user.id in _promo_states and m.text and not m.text.startswith("/")))
    def on_promo_input(message):
        _promo_states.pop(message.from_user.id,None); ok,msg=redeem_promo(message.from_user.id,message.text,message.from_user.username or ""); bot.reply_to(message,msg)





    @bot.message_handler(content_types=["photo"])
    def design_photo(message):
        cap=(message.caption or "").strip()
        if not is_admin(message.from_user.id) or not cap.lower().startswith("designpic"): return
        parts=cap.split()
        if len(parts)!=2 or not parts[1].isdigit(): bot.reply_to(message,"Caption photo: designpic ID"); return
        fid=message.photo[-1].file_id
        with db() as c: c.execute("UPDATE design_sources SET image_url=? WHERE id=?",("tgfile:"+fid,int(parts[1]))); c.commit()
        bot.reply_to(message,"✅ Design picture saved")
    @bot.message_handler(commands=["designpic"])
    def cmd_designpic(message):
        if not is_admin(message.from_user.id): return
        parts=[x.strip() for x in message.text.split(None,1)[1].split("|",1)] if len(message.text.split(None,1))>1 else []
        if len(parts)!=2 or not parts[0].isdigit(): bot.reply_to(message,"Usage: /designpic ID | image URL"); return
        with db() as c: c.execute("UPDATE design_sources SET image_url=? WHERE id=?",(parts[1],int(parts[0]))); c.commit()
        bot.reply_to(message,"✅ Design picture saved")
    @bot.callback_query_handler(func=lambda c: c.data in ("ov_ban_ask","ov_unban_ask","ov_maint","ov_history","ov_bcast_subs"))
    def cb_new_admin(call):
        uid=call.from_user.id
        if not is_admin(uid) or (call.data not in ("ov_ban_ask","ov_unban_ask") and not is_owner(uid)): bot.answer_callback_query(call.id,"Owner only",show_alert=True); return
        if call.data=="ov_maint":
            if not is_owner(uid): bot.answer_callback_query(call.id,"Owner only",show_alert=True); return
            val="0" if maintenance_on() else "1"
            with db() as c: c.execute("INSERT INTO settings(key,value) VALUES('maintenance',?) ON CONFLICT(key) DO UPDATE SET value=?",(val,val)); c.commit()
            bot.answer_callback_query(call.id,"Maintenance "+("ON" if val=="1" else "OFF"));
            if True:
                try:
                    with db() as c: rows=c.execute("SELECT tg_id FROM users").fetchall()
                    for r in rows:
                        try: bot.send_message(r["tg_id"],"🛠️ CPM1 Big Boy Pickle Bot is under maintenance. We will be back soon. Thank you for your patience." if val=="1" else "✅ Maintenance off — enjoy!")
                        except Exception: pass
                except Exception: pass
            bot.send_message(call.message.chat.id,"🛠️ Maintenance "+("ON — only owner can use bot" if val=="1" else "OFF"),reply_markup=_ov_main_kb(uid)); return
        if call.data=="ov_history":
            with db() as c:
                rows=c.execute("SELECT * FROM clone_history ORDER BY id DESC LIMIT 30").fetchall(); tot=c.execute("SELECT COALESCE(SUM(count),0) s,COUNT(*) n FROM clone_history").fetchone()
            txt="🧾 Clone History\nJobs: %d · Accounts: %d\n"%(tot["n"],tot["s"])+"\n".join("%s · %s · %d · %s"%(r["tg_id"],r["kind"],r["count"],time.strftime("%m/%d %H:%M",time.localtime(r["created_at"]))) for r in rows)
            bot.send_message(call.message.chat.id,txt[:3500] or "No history",reply_markup=_ov_main_kb(uid)); return
        mode={"ov_ban_ask":"ban","ov_unban_ask":"unban","ov_bcast_subs":"broadcast_subs"}[call.data]; _ov_states[uid]={"mode":mode}
        bot.send_message(call.message.chat.id,"Send user ID to ban:" if mode=="ban" else "Send user ID to unban:" if mode=="unban" else "Send broadcast message for subscribers only:",reply_markup=_ov_cancel_kb())
    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("canceljob_"))
    def cb_canceljob(call):
        if not is_admin(call.from_user.id):
            bot.answer_callback_query(call.id,"Admin only",show_alert=True); return
        jid=call.data[len("canceljob_"):]; _cancelled_jobs.add(jid); job_set(jid,status="cancelled",message="Cancelled by admin")
        bot.answer_callback_query(call.id,"Cancelling")
        bot.send_message(call.message.chat.id,"🛑 Bulk clone cancel requested")

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("receipt_"))
    def cb_receipt(call):
        bot.answer_callback_query(call.id, "Payments are disabled", show_alert=True)

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("approve_"))
    def cb_approve(call):
        if not is_admin(call.from_user.id):
            bot.answer_callback_query(call.id, "Admin only")
            return
        rest = call.data[len("approve_"):]
        try:
            tid_s, plan = rest.split("_", 1)
            tid = int(tid_s)
        except Exception:
            bot.answer_callback_query(call.id, "Bad data")
            return
        if plan not in PLANS:
            bot.answer_callback_query(call.id, "Invalid plan")
            return
        upsert_user(tid)
        set_subscription(tid, plan)
        st = sub_status(tid)
        bot.answer_callback_query(call.id, "Activated")
        try:
            bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
        except Exception:
            pass
        bot.send_message(call.message.chat.id, "✅ Activated <b>%s</b> for <code>%s</code> until %s" % (PLANS[plan]["label"], tid, st.get("expires_str")))
        try:
            bot.send_message(tid, "✅ Access activated.\nPlan: <b>%s</b>\nExpires: %s" % (PLANS[plan]["label"], st.get("expires_str")))
        except Exception:
            pass

    @bot.message_handler(content_types=["photo", "document"])
    def on_receipt_media(message):
        uid = message.from_user.id
        if uid in _pending_receipt:
            _pending_receipt.pop(uid, None)
            bot.reply_to(message, "Payments & receipt submissions are currently disabled. Contact admin with your Telegram ID.")

    @bot.callback_query_handler(func=lambda c: c.data == "back_start")
    def cb_back_start(call):
        bot.answer_callback_query(call.id)
        try:
            bot.edit_message_text(
                start_text(call.from_user),
                call.message.chat.id,
                call.message.message_id,
                reply_markup=webapp_kb(call.from_user.id),
                parse_mode="HTML",
            )
        except Exception:
            bot.send_message(call.message.chat.id, start_text(call.from_user), reply_markup=webapp_kb(call.from_user.id))

    @bot.message_handler(commands=["stats"])
    def cmd_stats(message):
        if not is_admin(message.from_user.id):
            bot.reply_to(message, "Admin only.")
            return
        now = time.time()
        with db() as c:
            total = c.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
            active = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE sub_expires IS NOT NULL AND sub_expires > ?",
                (now,),
            ).fetchone()["n"]
            day_1 = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE sub_plan='1day' AND sub_expires > ?",
                (now,),
            ).fetchone()["n"]
            day_3 = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE sub_plan='3day' AND sub_expires > ?",
                (now,),
            ).fetchone()["n"]
            day_10 = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE sub_plan='10day' AND sub_expires > ?",
                (now,),
            ).fetchone()["n"]
            day_30 = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE sub_plan='30day' AND sub_expires > ?",
                (now,),
            ).fetchone()["n"]
            lifetime = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE sub_plan='lifetime' AND sub_expires > ?",
                (now,),
            ).fetchone()["n"]
            seen_24h = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE last_seen IS NOT NULL AND last_seen > ?",
                (now - 86400,),
            ).fetchone()["n"]
            joined_24h = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE joined_at IS NOT NULL AND joined_at > ?",
                (now - 86400,),
            ).fetchone()["n"]
            try:
                clones_tracked = c.execute("SELECT COUNT(*) AS n FROM clone_cooldown").fetchone()["n"]
            except Exception:
                clones_tracked = 0
        text = (
            "<b>cmp1 pickle tool · Stats</b>\n\n"
            "👥 Total users: <b>%d</b>\n"
            "✅ Active subs: <b>%d</b>\n"
            "· 1 day: %d\n"
            "· 3 days: %d\n"
            "· 10 days: %d\n"
            "· 30 days: %d\n"
            "· Lifetime: %d\n\n"
            "🟢 Online 24h: <b>%d</b>\n"
            "🆕 Joined 24h: <b>%d</b>\n"
            "🧬 Users with clone cooldown: %d\n"
            "🆓 Free access: ❌ OFF\n"
            "💳 Payments / Stars: ❌ OFF\n"
            "⏱ Cooldowns: Owner = None (5,000 limit) · Admin = 30 min · Non-admin = 45 min"
        ) % (
            total, active, day_1, day_3, day_10, day_30, lifetime,
            seen_24h, joined_24h, clones_tracked,
        )
        bot.reply_to(message, text, parse_mode="HTML")

    @bot.message_handler(commands=["broadcast"])
    def cmd_broadcast(message):
        if not is_admin(message.from_user.id):
            bot.reply_to(message, "Admin only.")
            return
        text = (message.text or "")
        parts = text.split(None, 1)
        if len(parts) < 2 or not parts[1].strip():
            bot.reply_to(
                message,
                "Usage:\n<code>/broadcast Your message here</code>\n\n"
                "Sends to all users in the database.",
                parse_mode="HTML",
            )
            return
        payload = parts[1].strip()
        with db() as c:
            rows = c.execute("SELECT tg_id FROM users").fetchall()
        ids = [int(r["tg_id"]) for r in rows if r["tg_id"]]
        bot.reply_to(message, "📢 Broadcasting to %d users…" % len(ids))

        def _run():
            ok = fail = 0
            body = "📢 <b>Announcement</b>\n\n" + payload
            for tid in ids:
                try:
                    bot.send_message(tid, body, parse_mode="HTML")
                    ok += 1
                except Exception:
                    fail += 1
                time.sleep(0.05)
            try:
                bot.send_message(
                    message.chat.id,
                    "✅ Broadcast done\nSent: <b>%d</b>\nFailed: <b>%d</b>" % (ok, fail),
                    parse_mode="HTML",
                )
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    @bot.message_handler(commands=["sub", "plans", "subscribe", "buy"])
    def cmd_sub(message):
        upsert_user(message.from_user.id, message.from_user.username, message.from_user.first_name)
        bot.reply_to(
            message,
            "<b>Plans</b>\nPayments & Stars are currently disabled.\n"
            "Contact admin with your Telegram ID (<code>%s</code>) to be added." % message.from_user.id,
            reply_markup=plans_kb(),
            parse_mode="HTML",
        )

    @bot.message_handler(commands=["givesub"])
    def cmd_givesub(message):
        if not is_admin(message.from_user.id):
            return
        parts = (message.text or "").split()
        if len(parts) < 3:
            bot.reply_to(message, "Usage: /givesub &lt;tg_id&gt; &lt;1day|3day|10day|30day|lifetime&gt;")
            return
        try:
            tid = int(parts[1])
        except Exception:
            bot.reply_to(message, "Invalid id")
            return
        plan = parts[2].lower()
        if plan not in PLANS:
            bot.reply_to(message, "Invalid plan. Use: 1day, 3day, 10day, 30day, lifetime")
            return
        upsert_user(tid)
        set_subscription(tid, plan)
        st = sub_status(tid)
        bot.reply_to(message, "✅ %s → <code>%s</code> until %s" % (PLANS[plan]["label"], tid, st.get("expires_str")))
        try:
            bot.send_message(tid, "✅ Access added: <b>%s</b>" % PLANS[plan]["label"])
        except Exception:
            pass

    @bot.message_handler(commands=["remsub"])
    def cmd_remsub(message):
        if not is_admin(message.from_user.id):
            return
        parts = (message.text or "").split()
        if len(parts) < 2:
            return
        try:
            tid = int(parts[1])
        except Exception:
            return
        if tid==int(OWNER_ID) and not is_owner(message.from_user.id):
            owner_alert("@%s (<code>%s</code>)"%(message.from_user.username or "-",message.from_user.id),"remove")
            bot.reply_to(message,"🚨 You cannot remove the owner. Owner has been notified."); return
        clear_subscription(tid)
        bot.reply_to(message, "Removed <code>%s</code>" % tid)

    @bot.message_handler(commands=["users", "list"])
    def cmd_users(message):
        if not is_admin(message.from_user.id):
            bot.reply_to(message, "Admin only")
            return
        with db() as c:
            rows = c.execute(
                "SELECT tg_id, username, sub_plan, sub_expires FROM users ORDER BY last_seen DESC LIMIT 50"
            ).fetchall()
        now = time.time()
        lines = []
        for r in rows:
            active = r["sub_expires"] and float(r["sub_expires"]) > now
            lines.append(
                "%s <code>%s</code> @%s %s"
                % ("OK" if active else "NO", r["tg_id"], r["username"] or "—", r["sub_plan"] or "-")
            )
        bot.send_message(
            message.chat.id,
            "<b>Users</b> (%d)\n\n%s" % (len(lines), "\n".join(lines) or "None"),
            parse_mode="HTML",
        )

    _ov_states: dict[int, dict] = {}

    def _ov_cancel_kb():
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("❌ Cancel", callback_data="ov_panel"))
        return kb

    def _ov_main_kb(uid: int):
        kb = types.InlineKeyboardMarkup(row_width=2)
        if not is_owner(uid):
            kb.row(types.InlineKeyboardButton("➕ Add Person",callback_data="ov_grant_pick"),types.InlineKeyboardButton("➖ Remove Person",callback_data="ov_revoke_ask"))
            kb.row(types.InlineKeyboardButton("🚫 Ban User",callback_data="ov_ban_ask"),types.InlineKeyboardButton("✅ Unban User",callback_data="ov_unban_ask"))
            kb.row(types.InlineKeyboardButton("⏱ Reset Generator Cooldown",callback_data="ov_cd_ask"))
            kb.row(types.InlineKeyboardButton("🔙 Main Menu",callback_data="back_start"))
            return kb
        kb.row(types.InlineKeyboardButton("📩 Sub Requests", callback_data="ov_subreqs"),types.InlineKeyboardButton("🎟️ Promo Codes", callback_data="ov_promo"))
        kb.row(types.InlineKeyboardButton("🎨 Design Sources", callback_data="ov_design"),types.InlineKeyboardButton("🗺️ Map Presets", callback_data="ov_map_presets"))
        kb.row(types.InlineKeyboardButton("🧾 Clone History", callback_data="ov_history"))
        kb.row(types.InlineKeyboardButton("🚫 Ban User",callback_data="ov_ban_ask"),types.InlineKeyboardButton("✅ Unban User",callback_data="ov_unban_ask"))
        kb.row(types.InlineKeyboardButton("🛠️ Maintenance: "+("ON" if maintenance_on() else "OFF"),callback_data="ov_maint"),types.InlineKeyboardButton("📢 Broadcast Subs",callback_data="ov_bcast_subs"))
        kb.row(
            types.InlineKeyboardButton("➕ Grant Sub", callback_data="ov_grant_pick"),
            types.InlineKeyboardButton("➖ Revoke Sub", callback_data="ov_revoke_ask"),
        )
        kb.row(
            types.InlineKeyboardButton("👥 Recent Users", callback_data="ov_users"),
            types.InlineKeyboardButton("🔎 User Lookup", callback_data="ov_lookup_ask"),
        )
        kb.row(
            types.InlineKeyboardButton("⏱ Reset Cooldown", callback_data="ov_cd_ask"),
            types.InlineKeyboardButton("📢 Broadcast", callback_data="ov_bcast_ask"),
        )
        kb.row(
            types.InlineKeyboardButton("📈 Telemetry", callback_data="ov_stats"),
            types.InlineKeyboardButton("🛡️ Admins", callback_data="ov_admins"),
        )
        if is_owner(uid):
            kb.row(
                types.InlineKeyboardButton("👑 Add Admin", callback_data="ov_add_admin"),
                types.InlineKeyboardButton("🗑️ Remove Admin", callback_data="ov_rem_admin"),
            )
        kb.row(types.InlineKeyboardButton("🖥️ Server Status", callback_data="ov_server"),types.InlineKeyboardButton("🔄 Update Bot",callback_data="ov_update"))
        kb.row(
            types.InlineKeyboardButton("🔄 Refresh", callback_data="ov_panel"),
            types.InlineKeyboardButton("🔙 Main Menu", callback_data="back_start"),
        )
        return kb

    def _ov_plan_kb():
        kb = types.InlineKeyboardMarkup(row_width=2)
        for key, p in PLANS.items():
            kb.add(types.InlineKeyboardButton(
                "%s (%dd)" % (p["label"], p["days"]),
                callback_data="ov_grant_plan_%s" % key,
            ))
        kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="ov_panel"))
        return kb

    def _ov_dashboard_text(uid: int) -> str:
        load_admins()
        now = time.time()
        with db() as c:
            total = c.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
            active = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE sub_expires IS NOT NULL AND sub_expires > ?",
                (now,),
            ).fetchone()["n"]
            seen_24h = c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE last_seen IS NOT NULL AND last_seen > ?",
                (now - 86400,),
            ).fetchone()["n"]
            try:
                cds = c.execute("SELECT COUNT(*) AS n FROM clone_cooldown").fetchone()["n"]
            except Exception:
                cds = 0
        role = "👑 Owner" if is_owner(uid) else "🛡️ Admin"
        return (
            "👑 <b>OVERSEER ADMIN PANEL</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "🎖️ Role: <b>%s</b> (<code>%s</code>)\n"
            "🌐 Mini App: <code>%s</code>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "👥 Total Users: <b>%d</b>\n"
            "✅ Active Subscriptions: <b>%d</b>\n"
            "🟢 Active (24h): <b>%d</b>\n"
            "⏱ Cooldown Entries: <b>%d</b>\n"
            "🛡️ Admins Count: <b>%d</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "<i>Select an action below or use slash commands.</i>"
        ) % (role, uid, WEBAPP_URL, total, active, seen_24h, cds, len(ADMIN_IDS))

    def _send_or_edit_ov(chat_id: int, message_id: int | None, text: str, reply_markup):
        if message_id:
            try:
                bot.edit_message_text(text, chat_id, message_id, reply_markup=reply_markup, parse_mode="HTML")
                return
            except Exception:
                pass
        bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode="HTML")

    @bot.message_handler(commands=["admin", "overseer"])
    def cmd_admin(message):
        uid = message.from_user.id
        if not is_admin(uid):
            return
        _ov_states.pop(uid, None)
        bot.send_message(
            message.chat.id,
            _ov_dashboard_text(uid),
            reply_markup=_ov_main_kb(uid),
            parse_mode="HTML",
        )

    @bot.message_handler(commands=["addadmin"])
    def cmd_addadmin(message):
        uid = message.from_user.id
        if not is_owner(uid):
            bot.reply_to(message, "👑 Owner only.")
            return
        parts = (message.text or "").split()
        if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
            bot.reply_to(message, "Usage: /addadmin &lt;tg_id&gt;", parse_mode="HTML")
            return
        target = int(parts[1])
        add_admin_id(target)
        bot.reply_to(message, "✅ Added admin: <code>%d</code>" % target, parse_mode="HTML")

    @bot.message_handler(commands=["remadmin", "deladmin"])
    def cmd_remadmin(message):
        uid = message.from_user.id
        if not is_owner(uid):
            bot.reply_to(message, "👑 Owner only.")
            return
        parts = (message.text or "").split()
        if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
            bot.reply_to(message, "Usage: /remadmin &lt;tg_id&gt;", parse_mode="HTML")
            return
        target = int(parts[1])
        ok, msg = remove_admin_id(target)
        bot.reply_to(message, ("✅ " if ok else "❌ ") + msg)

    @bot.message_handler(commands=["resetcd"])
    def cmd_resetcd(message):
        uid = message.from_user.id
        if not is_admin(uid):
            return
        parts = (message.text or "").split()
        if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
            bot.reply_to(message, "Usage: /resetcd &lt;tg_id&gt;", parse_mode="HTML")
            return
        target = int(parts[1])
        reset_user_cooldown(target)
        bot.reply_to(message, "✅ Reset clone cooldown for <code>%d</code>" % target, parse_mode="HTML")

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("ov_"))
    def cb_overseer(call):
        uid = call.from_user.id
        if not is_admin(uid) or (not is_owner(uid) and not (call.data in ("ov_panel","ov_grant_pick","ov_revoke_ask","ov_cd_ask") or str(call.data).startswith("ov_grant_plan_"))):
            bot.answer_callback_query(call.id, "Owner only", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        data = call.data
        chat_id = call.message.chat.id
        msg_id = call.message.message_id

        if data == "ov_update":
            _send_or_edit_ov(chat_id,msg_id,"🔄 Updating bot...",_ov_main_kb(uid))
            import subprocess,threading as _th
            def _upd():
                subprocess.run(["git","pull"],cwd=str(ROOT))
                subprocess.run(["sudo","systemctl","restart","botbot"])
            _th.Thread(target=_upd,daemon=True).start(); return
        if data == "ov_server":
            _send_or_edit_ov(chat_id, msg_id, _server_status_text(), _ov_main_kb(uid)); return
        if data == "ov_panel":
            _ov_states.pop(uid, None)
            _send_or_edit_ov(chat_id, msg_id, _ov_dashboard_text(uid), _ov_main_kb(uid))
            return


        if data=="ov_subreqs":
            reqs=pending_sub_requests()
            if not reqs:
                _send_or_edit_ov(chat_id,msg_id,"📩 <b>SUB REQUESTS</b>\nNone pending.",_ov_main_kb(uid)); return
            _send_or_edit_ov(chat_id,msg_id,"📩 <b>SUB REQUESTS</b>\nPick days for each:",_ov_main_kb(uid))
            for r in reqs:
                bot.send_message(chat_id,"#%d @%s (<code>%s</code>) requested <b>%s</b>"%(r["id"],r["username"] or "-",r["tg_id"],PLANS.get(r["plan"],{}).get("label",r["plan"])),reply_markup=request_kb(r["id"]),parse_mode="HTML")
            return


        if data=="ov_promo":
            kb=types.InlineKeyboardMarkup(row_width=2)
            kb.row(types.InlineKeyboardButton("➕ Create Promo",callback_data="ov_promo_create"),types.InlineKeyboardButton("📋 List Promos",callback_data="ov_promo_list"))
            kb.row(types.InlineKeyboardButton("👥 Redeemed List",callback_data="ov_promo_redeemed"),types.InlineKeyboardButton("🧹 Clear Redeemed",callback_data="ov_promo_clear"))
            kb.row(types.InlineKeyboardButton("🔙 Back",callback_data="ov_panel"))
            _send_or_edit_ov(chat_id,msg_id,"🎟️ <b>PROMO CODES</b>",kb); return
        if data=="ov_promo_create":
            _ov_states[uid]={"mode":"promo_code","msg_id":msg_id}
            _send_or_edit_ov(chat_id,msg_id,"🎟️ Send promo code text (example FREE7):",_ov_cancel_kb()); return
        if data=="ov_promo_list":
            with db() as c: rows=c.execute("SELECT * FROM promo_codes ORDER BY created_at DESC LIMIT 25").fetchall()
            lines=["<code>%s</code> · %dd · uses %d%s"%(r["code"],r["days"],r["uses"],("/"+str(r["max_uses"])) if r["max_uses"] else "") for r in rows]
            kb=types.InlineKeyboardMarkup(row_width=1)
            for r in rows: kb.row(types.InlineKeyboardButton("❌ Cancel %s"%r["code"],callback_data="ov_promo_del_%s"%r["code"]))
            kb.row(types.InlineKeyboardButton("🔙 Back",callback_data="ov_promo"))
            _send_or_edit_ov(chat_id,msg_id,"🎟️ <b>PROMO CODES</b>\n"+("\n".join(lines) or "None"),kb); return
        if data.startswith("ov_promo_del_"):
            code=data[len("ov_promo_del_"):]
            with db() as c: c.execute("DELETE FROM promo_codes WHERE code=?",(code,)); c.commit()
            _send_or_edit_ov(chat_id,msg_id,"❌ Promo cancelled: <code>%s</code>"%code,_ov_main_kb(uid)); return


        if data=="ov_promo_redeemed":
            with db() as c: rows=c.execute("SELECT r.code,r.tg_id,r.redeemed_at,u.username FROM promo_redemptions r LEFT JOIN users u ON u.tg_id=r.tg_id ORDER BY r.redeemed_at DESC LIMIT 50").fetchall()
            lines=["<code>%s</code> · ID <code>%s</code> @%s"%(r["code"],r["tg_id"],r["username"] or "-") for r in rows]
            _send_or_edit_ov(chat_id,msg_id,"👥 <b>REDEEMED LIST</b>\n"+("\n".join(lines) or "None yet"),_ov_main_kb(uid)); return
        if data=="ov_promo_clear":
            with db() as c: c.execute("DELETE FROM promo_redemptions"); c.execute("UPDATE promo_codes SET uses=0"); c.commit()
            _send_or_edit_ov(chat_id,msg_id,"🧹 Redeemed list cleared. Promo uses reset.",_ov_main_kb(uid)); return


        if data=="ov_design":
            with db() as c: rows=c.execute("SELECT id,name,category FROM design_sources WHERE active=1 ORDER BY id").fetchall()
            lines=["%d. %s [%s]"%(r["id"],r["name"],r["category"]) for r in rows]
            kb=types.InlineKeyboardMarkup(row_width=2)
            for r in rows: kb.row(types.InlineKeyboardButton("🗑 Remove %s. %s"%(r[0],r[1]),callback_data="ov_design_del_%s"%r[0]))
            kb.row(types.InlineKeyboardButton("➕ Add One",callback_data="ov_design_add"),types.InlineKeyboardButton("📋 Add Many",callback_data="ov_design_many"))
            kb.row(types.InlineKeyboardButton("🔙 Back",callback_data="ov_panel"))
            _send_or_edit_ov(chat_id,msg_id,"🎨 <b>DESIGN SOURCES</b>\n"+("\n".join(lines) or "None yet"),kb); return
        if data.startswith("ov_design_del_"):
            with db() as c: c.execute("UPDATE design_sources SET active=0 WHERE id=?",(data.rsplit("_",1)[1],)); c.commit()
            bot.answer_callback_query(call.id,"Removed"); data="ov_design"
            with db() as c: rows=c.execute("SELECT id,name,category FROM design_sources WHERE active=1 ORDER BY id").fetchall()
            kb=types.InlineKeyboardMarkup(); lines=["%s. %s [%s]"%tuple(r) for r in rows]
            for r in rows: kb.row(types.InlineKeyboardButton("🗑 Remove %s. %s"%(r[0],r[1]),callback_data="ov_design_del_%s"%r[0]))
            kb.row(types.InlineKeyboardButton("➕ Add One",callback_data="ov_design_add"),types.InlineKeyboardButton("📋 Add Many",callback_data="ov_design_many"))
            kb.row(types.InlineKeyboardButton("⬅️ Back",callback_data="ov_panel"))
            _send_or_edit_ov(chat_id,msg_id,"🎨 <b>DESIGN SOURCES</b>\n"+("\n".join(lines) or "None yet"),kb); return
        if data=="ov_design_add":
            _ov_states[uid]={"mode":"design_name"}; _send_or_edit_ov(chat_id,msg_id,"🎨 Send design name:",_ov_cancel_kb()); return
        if data=="ov_design_many":
            _ov_states[uid]={"mode":"design_many"}; _send_or_edit_ov(chat_id,msg_id,"📋 Paste one per line:\nName | Category | Description | email | password",_ov_cancel_kb()); return

        if data == "ov_map_presets":
            with db() as c: rows=c.execute("SELECT preset,email FROM map_presets ORDER BY preset").fetchall()
            configured={r["preset"]:r["email"] for r in rows}
            kb=types.InlineKeyboardMarkup(row_width=1)
            for name in ("House 1","House 2","House 3"):
                kb.add(types.InlineKeyboardButton(("✅ " if name in configured else "➕ ")+name+(" · "+configured[name] if name in configured else " · Not set"),callback_data="ov_map_set_"+name.replace(" ","_")))
            kb.add(types.InlineKeyboardButton("🔙 Back",callback_data="ov_panel"))
            _send_or_edit_ov(chat_id,msg_id,"🗺️ <b>MAP SOURCE PRESETS</b>\\nAdd or replace each House source account.",kb); return
        if data.startswith("ov_map_set_"):
            preset=data.replace("ov_map_set_","").replace("_"," ")
            if preset not in ("House 1","House 2","House 3"): return
            _ov_states[uid]={"mode":"map_preset_email","preset":preset,"msg_id":msg_id}
            _send_or_edit_ov(chat_id,msg_id,"🗺️ <b>"+preset+"</b>\\nSend the source account email:",_ov_cancel_kb()); return

        if data == "ov_stats":
            now = time.time()
            with db() as c:
                total = c.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
                active = c.execute(
                    "SELECT COUNT(*) AS n FROM users WHERE sub_expires IS NOT NULL AND sub_expires > ?",
                    (now,),
                ).fetchone()["n"]
                counts = {}
                for pk in PLANS:
                    counts[pk] = c.execute(
                        "SELECT COUNT(*) AS n FROM users WHERE sub_plan=? AND sub_expires > ?",
                        (pk, now),
                    ).fetchone()["n"]
                seen_24h = c.execute(
                    "SELECT COUNT(*) AS n FROM users WHERE last_seen IS NOT NULL AND last_seen > ?",
                    (now - 86400,),
                ).fetchone()["n"]
                joined_24h = c.execute(
                    "SELECT COUNT(*) AS n FROM users WHERE joined_at IS NOT NULL AND joined_at > ?",
                    (now - 86400,),
                ).fetchone()["n"]
            plan_lines = "\n".join("· %s: <b>%d</b>" % (PLANS[k]["label"], counts[k]) for k in PLANS)
            text = (
                "📈 <b>OVERSEER TELEMETRY</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "👥 Total Users: <b>%d</b>\n"
                "✅ Active Subs: <b>%d</b>\n"
                "%s\n\n"
                "🟢 Online (24h): <b>%d</b>\n"
                "🆕 Joined (24h): <b>%d</b>\n"
                "🛡️ Admins: <b>%d</b>"
            ) % (total, active, plan_lines, seen_24h, joined_24h, len(ADMIN_IDS))
            _send_or_edit_ov(chat_id, msg_id, text, _ov_main_kb(uid))
            return

        if data == "ov_admins":
            admins = load_admins()
            lines = []
            for aid in admins:
                tag = "👑 Owner" if is_owner(aid) else "🛡️ Admin"
                lines.append("%s · <code>%d</code>" % (tag, aid))
            text = "🛡️ <b>ADMIN ROSTER</b>\n━━━━━━━━━━━━━━━━━━━━\n" + ("\n".join(lines) or "None")
            _send_or_edit_ov(chat_id, msg_id, text, _ov_main_kb(uid))
            return

        if data == "ov_users":
            with db() as c:
                rows = c.execute(
                    "SELECT tg_id, username, first_name, sub_plan, sub_expires FROM users ORDER BY last_seen DESC LIMIT 25"
                ).fetchall()
            now = time.time()
            lines = []
            for r in rows:
                active = bool(r["sub_expires"] and float(r["sub_expires"]) > now)
                uname = ("@" + r["username"]) if r["username"] else (r["first_name"] or "—")
                plan_str = r["sub_plan"] if active else "none"
                lines.append("%s <code>%d</code> %s [%s]" % ("✅" if active else "⚪", r["tg_id"], uname, plan_str))
            text = "👥 <b>RECENT USERS (TOP 25)</b>\n━━━━━━━━━━━━━━━━━━━━\n" + ("\n".join(lines) or "No users yet.")
            _send_or_edit_ov(chat_id, msg_id, text, _ov_main_kb(uid))
            return

        if data == "ov_grant_pick":
            _send_or_edit_ov(chat_id, msg_id, "➕ <b>SELECT SUBSCRIPTION PLAN</b>", _ov_plan_kb())
            return

        if data.startswith("ov_grant_plan_"):
            plan_key = data[len("ov_grant_plan_"):]
            if plan_key not in PLANS:
                return
            _ov_states[uid] = {"mode": "grant_sub", "plan": plan_key, "msg_id": msg_id}
            _send_or_edit_ov(
                chat_id,
                msg_id,
                "➕ <b>GRANT %s</b>\nSend the target Telegram user ID:" % PLANS[plan_key]["label"].upper(),
                _ov_cancel_kb(),
            )
            return

        if data == "ov_revoke_ask":
            _ov_states[uid] = {"mode": "revoke_sub", "msg_id": msg_id}
            _send_or_edit_ov(chat_id, msg_id, "➖ <b>REVOKE SUBSCRIPTION</b>\nSend the target Telegram user ID:", _ov_cancel_kb())
            return

        if data == "ov_lookup_ask":
            _ov_states[uid] = {"mode": "lookup_user", "msg_id": msg_id}
            _send_or_edit_ov(chat_id, msg_id, "🔎 <b>USER LOOKUP</b>\nSend the target Telegram user ID:", _ov_cancel_kb())
            return

        if data == "ov_cd_ask":
            _ov_states[uid] = {"mode": "reset_cd", "msg_id": msg_id}
            _send_or_edit_ov(chat_id, msg_id, "⏱ <b>RESET CLONE COOLDOWN</b>\nSend the target Telegram user ID:", _ov_cancel_kb())
            return

        if data == "ov_bcast_ask":
            _ov_states[uid] = {"mode": "broadcast", "msg_id": msg_id}
            _send_or_edit_ov(chat_id, msg_id, "📢 <b>BROADCAST MESSAGE</b>\nSend the announcement text to deliver to all users:", _ov_cancel_kb())
            return

        if data == "ov_add_admin":
            if not is_owner(uid):
                bot.answer_callback_query(call.id, "Owner only", show_alert=True)
                return
            _ov_states[uid] = {"mode": "add_admin", "msg_id": msg_id}
            _send_or_edit_ov(chat_id, msg_id, "👑 <b>ADD ADMIN</b>\nSend the Telegram user ID to promote:", _ov_cancel_kb())
            return

        if data == "ov_rem_admin":
            if not is_owner(uid):
                bot.answer_callback_query(call.id, "Owner only", show_alert=True)
                return
            _ov_states[uid] = {"mode": "rem_admin", "msg_id": msg_id}
            _send_or_edit_ov(chat_id, msg_id, "🗑️ <b>REMOVE ADMIN</b>\nSend the Telegram user ID to demote:", _ov_cancel_kb())
            return

    @bot.message_handler(
        func=lambda m: bool(m.from_user and m.from_user.id in _ov_states and m.text and not m.text.startswith("/"))
    )
    def _on_overseer_input(message):
        uid = message.from_user.id
        st_data = _ov_states.pop(uid, None)
        if not st_data or not is_admin(uid):
            return
        mode = st_data.get("mode")
        raw = (message.text or "").strip()
        chat_id = message.chat.id
        if mode=="subreq_custom":
            _r=raw.strip().lower(); days=36500 if _r=="lifetime" else float(_r[:-1])/24 if _r.endswith("h") else float(_r[:-2])*30 if _r.endswith("mo") else float(_r[:-1])*365 if _r.endswith("y") else float(_r.rstrip("d"))
            rid=st_data["rid"]
            with db() as c: row=c.execute("SELECT * FROM sub_requests WHERE id=? AND status='pending'",(rid,)).fetchone()
            if not row: bot.reply_to(message,"Already handled"); return
            upsert_user(row["tg_id"]); set_subscription_days(row["tg_id"],days)
            with db() as c: c.execute("UPDATE sub_requests SET status='approved',decided_by=?,granted_days=? WHERE id=?",(uid,days,rid)); c.commit()
            bot.reply_to(message,"✅ Gave %g days"%days)
            try: bot.send_message(row["tg_id"],"✅ Subscription approved: %g days"%days)
            except Exception: pass
            return

        if mode=="promo_code":
            _ov_states[uid]={"mode":"promo_days","code":raw.strip().upper(),"msg_id":st_data.get("msg_id")}
            bot.reply_to(message,"How long for code %s? Send 5h, 1d, 1mo, 1y, or lifetime:"%raw.strip().upper()); return
        if mode=="promo_days":
            _r=raw.strip().lower(); _days=36500 if _r=="lifetime" else float(_r[:-1])/24 if _r.endswith("h") else float(_r[:-2])*30 if _r.endswith("mo") else float(_r[:-1])*365 if _r.endswith("y") else float(_r.rstrip("d"))
            _ov_states[uid]={"mode":"promo_limit","code":st_data["code"],"days":_days}
            bot.reply_to(message,"How many people can redeem it? Send limit number, or 0 for unlimited:"); return
        if mode=="promo_limit":
            if not raw.isdigit(): bot.reply_to(message,"Send limit number, or 0 unlimited"); return
            code=create_promo(st_data["code"],st_data["days"],uid,max_uses=int(raw))
            bot.reply_to(message,"✅ Promo created: <code>%s</code> · limit %s\nRedeem at @bigboycpm1bot\nUsers tap Redeem Promo or /redeem %s"%(code,raw if int(raw) else "unlimited",code),parse_mode="HTML"); return

        if mode=="map_preset_email":
            email=raw.strip()
            if not email or "@" not in email:
                _ov_states[uid]=st_data
                bot.reply_to(message,"❌ That email doesn't look valid. Send the source account email again."); return
            _ov_states[uid]={"mode":"map_preset_password","preset":st_data["preset"],"email":email,"msg_id":st_data.get("msg_id")}
            bot.reply_to(message,"Now send the source account password for "+st_data["preset"]+"."); return
        if mode=="map_preset_password":
            preset=st_data["preset"]; email=st_data["email"]
            password=message.text or ""
            # Acknowledge immediately; authentication can take several seconds.
            try: bot.delete_message(message.chat.id,message.message_id)
            except Exception: pass
            bot.send_message(chat_id,"🔐 Checking the "+preset+" source account now. Please wait...")
            def _verify_map_source():
                try:
                    from cpm1_core import nuker
                    checked=nuker.login(email,password)
                    if not isinstance(checked,dict) or not checked.get("ok"):
                        reason=(checked.get("message") if isinstance(checked,dict) else "") or "Login was rejected"
                        _ov_states[uid]={"mode":"map_preset_email","preset":preset,"msg_id":st_data.get("msg_id")}
                        bot.send_message(chat_id,"❌ "+preset+" source login failed: "+str(reason)[:100]+". Open Map Presets and try again.")
                        return
                    with db() as c:
                        c.execute("INSERT OR REPLACE INTO map_presets (preset,email,password,updated_at) VALUES (?,?,?,?)",(preset,email,password,time.time()))
                        c.commit()
                    _ov_states.pop(uid,None)
                    bot.send_message(chat_id,"✅ "+preset+" source account verified and saved. It is ready in Inject Maps.")
                except Exception as e:
                    _ov_states[uid]={"mode":"map_preset_email","preset":preset,"msg_id":st_data.get("msg_id")}
                    try: bot.send_message(chat_id,"❌ Couldn't save "+preset+" source: "+str(e)[:120]+". Open Map Presets and try again.")
                    except Exception: pass
            import threading as _map_threading
            _map_threading.Thread(target=_verify_map_source,daemon=True).start()
            return
        if mode=="design_name":
            _ov_states[uid]={"mode":"design_category","name":raw}; bot.reply_to(message,"Send category (Anime, Mixed, Clean, HD Logos, Other):"); return
        if mode=="design_category":
            _ov_states[uid]={"mode":"design_desc","name":st_data["name"],"category":raw}; bot.reply_to(message,"Send description:"); return
        if mode=="design_desc":
            _ov_states[uid]={"mode":"design_email","name":st_data["name"],"category":st_data["category"],"description":raw}; bot.reply_to(message,"Send source email:"); return
        if mode=="design_email":
            _ov_states[uid]={"mode":"design_pass","name":st_data["name"],"category":st_data["category"],"description":st_data["description"],"email":raw}; bot.reply_to(message,"Send source password:"); return
        if mode=="design_pass":
            with db() as c: cur=c.execute("INSERT INTO design_sources (name,category,description,email,password,active,created_at) VALUES (?,?,?,?,?,1,?)",(st_data["name"],st_data["category"],st_data["description"],st_data["email"],raw,time.time())); c.commit()
            bot.reply_to(message,"✅ Design source added #%d %s"%(cur.lastrowid,st_data["name"])); return
        if mode=="design_many":
            added=0
            with db() as c:
                for line in raw.splitlines():
                    parts=[x.strip() for x in line.split("|")]
                    if len(parts)==5:
                        c.execute("INSERT INTO design_sources (name,category,description,email,password,active,created_at) VALUES (?,?,?,?,?,1,?)",(*parts,time.time())); added+=1
                c.commit()
            bot.reply_to(message,"✅ Added %d design sources"%added); return
        if mode in ("ban","unban"):
            if not raw.lstrip("-").isdigit(): bot.reply_to(message,"Send numeric user ID"); return
            if int(raw)==int(OWNER_ID) and not is_owner(uid):
                owner_alert("@%s (<code>%s</code>)"%(message.from_user.username or "-",uid),mode)
                _ov_states.pop(uid,None); bot.reply_to(message,"🚨 You cannot %s the owner. Owner has been notified."%mode); return
            with db() as c:
                if mode=="ban": c.execute("INSERT OR REPLACE INTO banned_users VALUES(?,?,?)",(int(raw),uid,time.time()))
                else: c.execute("DELETE FROM banned_users WHERE tg_id=?",(int(raw),))
                c.commit()
            _ov_states.pop(uid,None); bot.reply_to(message,("🚫 Banned " if mode=="ban" else "✅ Unbanned ")+raw); return
        if mode=="broadcast_subs":
            _ov_states.pop(uid,None)
            with db() as c: ids=[r["tg_id"] for r in c.execute("SELECT tg_id FROM users WHERE sub_expires>? ",(time.time(),)).fetchall()]
            ok=fail=0
            for tid in ids:
                try: bot.send_message(int(tid),raw); ok+=1
                except Exception: fail+=1
            bot.reply_to(message,"📢 Subscriber broadcast done\nSent: %d · Failed: %d"%(ok,fail)); return
        if mode == "broadcast":
            with db() as c:
                rows = c.execute("SELECT tg_id FROM users").fetchall()
            ids = [int(r["tg_id"]) for r in rows if r["tg_id"]]
            bot.reply_to(message, "📢 Broadcasting to %d users…" % len(ids))

            def _bcast():
                ok = fail = 0
                body = "📢 <b>Announcement</b>\n\n" + raw
                for tid in ids:
                    try:
                        bot.send_message(tid, body, parse_mode="HTML")
                        ok += 1
                    except Exception:
                        fail += 1
                    time.sleep(0.05)
                try:
                    bot.send_message(
                        chat_id,
                        "✅ Broadcast complete\nSent: <b>%d</b> · Failed: <b>%d</b>" % (ok, fail),
                        reply_markup=_ov_main_kb(uid),
                        parse_mode="HTML",
                    )
                except Exception:
                    pass

            threading.Thread(target=_bcast, daemon=True).start()
            return

        if not raw.lstrip("-").isdigit():
            bot.reply_to(message, "❌ Invalid numeric Telegram ID.", reply_markup=_ov_main_kb(uid))
            return
        target = int(raw)

        if mode == "grant_sub":
            plan_key = st_data.get("plan", "1day")
            upsert_user(target)
            set_subscription(target, plan_key)
            info = sub_status(target)
            bot.reply_to(
                message,
                "✅ Granted <b>%s</b> to <code>%d</code> (expires %s)"
                % (PLANS[plan_key]["label"], target, info.get("expires_str", "—")),
                reply_markup=_ov_main_kb(uid),
                parse_mode="HTML",
            )
            try:
                bot.send_message(target, "✅ Access activated: <b>%s</b>" % PLANS[plan_key]["label"], parse_mode="HTML")
            except Exception:
                pass
            return

        if mode == "revoke_sub":
            if target==int(OWNER_ID) and not is_owner(uid):
                owner_alert("@%s (<code>%s</code>)"%(message.from_user.username or "-",uid),"remove")
                bot.reply_to(message,"🚨 You cannot remove the owner. Owner has been notified."); return
            clear_subscription(target)
            bot.reply_to(
                message,
                "🗑️ Revoked subscription for <code>%d</code>" % target,
                reply_markup=_ov_main_kb(uid),
                parse_mode="HTML",
            )
            return

        if mode == "lookup_user":
            u_row = get_user(target)
            if not u_row:
                bot.reply_to(message, "⚠️ User <code>%d</code> not found in DB." % target, reply_markup=_ov_main_kb(uid), parse_mode="HTML")
                return
            st = sub_status(target)
            cd_left = clone_cooldown_remaining(target)
            lim = clone_limit_for(target)
            txt = (
                "🔎 <b>USER PROFILE</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "🆔 ID: <code>%d</code>\n"
                "👤 Name: %s\n"
                "📱 Username: @%s\n"
                "📦 Sub Active: <b>%s</b> (%s · %s)\n"
                "🧬 Clone Limit: <b>%d</b>\n"
                "⏱ Cooldown Left: <b>%ds</b>"
            ) % (
                target,
                u_row.get("first_name") or "—",
                u_row.get("username") or "—",
                "Yes" if st.get("active") else "No",
                st.get("plan_label") or "None",
                st.get("remaining") or "—",
                lim,
                cd_left,
            )
            bot.reply_to(message, txt, reply_markup=_ov_main_kb(uid), parse_mode="HTML")
            return

        if mode == "reset_cd":
            reset_user_cooldown(target)
            bot.reply_to(
                message,
                "⏱ Reset clone cooldown for <code>%d</code>" % target,
                reply_markup=_ov_main_kb(uid),
                parse_mode="HTML",
            )
            return

        if mode == "add_admin":
            if not is_owner(uid):
                bot.reply_to(message, "👑 Owner only.", reply_markup=_ov_main_kb(uid))
                return
            add_admin_id(target)
            bot.reply_to(
                message,
                "👑 Promoted <code>%d</code> to Admin." % target,
                reply_markup=_ov_main_kb(uid),
                parse_mode="HTML",
            )
            return

        if mode == "rem_admin":
            if target==int(OWNER_ID) and not is_owner(uid):
                owner_alert("@%s (<code>%s</code>)"%(message.from_user.username or "-",uid),"remove admin")
                bot.reply_to(message,"🚨 You cannot remove the owner. Owner has been notified."); return
            if not is_owner(uid):
                bot.reply_to(message, "👑 Owner only.", reply_markup=_ov_main_kb(uid))
                return
            ok, msg = remove_admin_id(target)
            bot.reply_to(
                message,
                ("✅ " if ok else "❌ ") + msg,
                reply_markup=_ov_main_kb(uid),
            )
            return


if bot:
    @bot.pre_checkout_query_handler(func=lambda q: True)
    def pre_checkout(query):
        try:
            bot.answer_pre_checkout_query(query.id, ok=False, error_message="Contact owner @Tallshort420 to pay.")
        except Exception as e:
            print("pre_checkout", e)

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("stars_"))
    def cb_stars(call):
        bot.answer_callback_query(call.id, "Contact owner @Tallshort420 to pay.", show_alert=True)
    @bot.message_handler(content_types=["successful_payment"])
    def on_paid(message):
        bot.reply_to(message,"Contact owner @Tallshort420.")

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("money_"))
    def cb_money(call):
        bot.answer_callback_query(call.id, "Payments are disabled. Contact admin by ID.", show_alert=True)


def run_flask():
    flask_app.run(host="0.0.0.0", port=PORT, threaded=True, use_reloader=False)


if __name__ == "__main__":
    print("cmp1 pickle tool Mini App")
    print("WEBAPP_URL =", WEBAPP_URL)
    print("OWNER_ID =", OWNER_ID, "| ADMIN_IDS =", ADMIN_IDS)
    if bot:
        try:
            bot.remove_webhook()
            me = bot.get_me()
            print("Bot OK @%s" % me.username)
            try:
                bot.set_chat_menu_button(menu_button=types.MenuButtonWebApp(type="web_app", text="Open", web_app=types.WebAppInfo(url=WEBAPP_URL.rstrip("/")+"/login")))
                print("Menu button set to", WEBAPP_URL)
            except Exception as e:
                print("menu button", e)
        except Exception as e:
            print("Bot token issue:", e)
    threading.Thread(target=run_flask, daemon=True).start()
    if bot:
        while True:
            try:
                bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True, none_stop=True)
            except Exception as e:
                print("poll", e)
                time.sleep(3)
    else:
        run_flask()
