#!/usr/bin/env python3
"""cmp1 pickle tool — Mini App product (bot = launcher only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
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

BOT_TOKEN = os.environ.get("BOT_TOKEN", "9007266482:AAGeIlclvnGFQT5NYH9CVcFVLWr_ZTtsnJA")
_ADMIN_RAW = [int(x) for x in os.environ.get("ADMIN_IDS", "8387050494").split(",") if x.strip()]
ADMIN_IDS = set(_ADMIN_RAW)
OWNER_ID = _ADMIN_RAW[0] if _ADMIN_RAW else 8387050494
WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://2be2dfciwn.apps.bot-hosting.cloud").rstrip("/")
PORT = int(os.environ.get("SERVER_PORT") or os.environ.get("PORT") or "26644")

DB = str(ROOT / "miniapp.db")
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML") if BOT_TOKEN else None

PLANS = {
    "1day": {
        "label": "1 Day",
        "days": 1,
    },
    "3day": {
        "label": "3 Days",
        "days": 3,
    },
    "10day": {
        "label": "10 Days",
        "days": 10,
    },
    "30day": {
        "label": "30 Days",
        "days": 30,
    },
    "lifetime": {
        "label": "Lifetime",
        "days": 36500,
    },
}

# Payment methods and Stars are turned off; users are added by Telegram ID via admin.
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


_LOGIN_B64 = """PCFET0NUWVBFIGh0bWw+CjxodG1sIGxhbmc9ImVuIj4KPGhlYWQ+CjxtZXRhIGNoYXJzZXQ9InV0Zi04Ii8+CjxtZXRhIG5hbWU9InZpZXdwb3J0IiBjb250ZW50PSJ3aWR0aD1kZXZpY2Utd2lkdGgsIGluaXRpYWwtc2NhbGU9MSwgbWF4aW11bS1zY2FsZT0xLCB1c2VyLXNjYWxhYmxlPW5vIi8+Cjx0aXRsZT5jbXAxIHBpY2tsZSB0b29sIOKAlCBMb2dpbjwvdGl0bGU+CjxzY3JpcHQgc3JjPSJodHRwczovL3RlbGVncmFtLm9yZy9qcy90ZWxlZ3JhbS13ZWItYXBwLmpzIj48L3NjcmlwdD4KPHN0eWxlPgo6cm9vdCB7CiAgLS1iZzogIzBiMGIwZjsgLS1jYXJkOiMxNDE0MWE7IC0tbGluZTogcmdiYSgyNTUsMjU1LDI1NSwuMDgpOwogIC0tdGV4dDogI2Y0ZjRmNTsgLS1tdXRlZDogIzljYTNhZjsgLS1hY2NlbnQ6ICNhODU1Zjc7IC0tYWNjZW50MjogI2MwMjZkMzsKfQoqIHsgYm94LXNpemluZzogYm9yZGVyLWJveDsgbWFyZ2luOiAwOyBwYWRkaW5nOiAwOyB9CmJvZHkgewogIGZvbnQtZmFtaWx5OiAtYXBwbGUtc3lzdGVtLCBCbGlua01hY3N5c3RlbUZvbnQsICJTRiBQcm8gVGV4dCIsICJTZWdvZSBVSSIsIHN5c3RlbS11aSwgc2Fucy1zZXJpZjsKICBiYWNrZ3JvdW5kOiByYWRpYWwtZ3JhZGllbnQoZWxsaXBzZSBhdCB0b3AsICMxYTBhMmUgMCUsICMwYjBiMGYgNjAlKTsKICBjb2xvcjogdmFyKC0tdGV4dCk7IG1pbi1oZWlnaHQ6IDEwMHZoOyBwYWRkaW5nOiAyMHB4IDE2cHg7Cn0KLndyYXAgeyBtYXgtd2lkdGg6IDQyMHB4OyBtYXJnaW46IDAgYXV0bzsgbWluLWhlaWdodDogOTB2aDsgZGlzcGxheTogZmxleDsgZmxleC1kaXJlY3Rpb246IGNvbHVtbjsganVzdGlmeS1jb250ZW50OiBjZW50ZXI7IH0KLmJyYW5kIHsgdGV4dC1hbGlnbjogY2VudGVyOyBmb250LXdlaWdodDogODAwOyBmb250LXNpemU6IDEuMzVyZW07IGxldHRlci1zcGFjaW5nOiAuMDJlbTsKICBiYWNrZ3JvdW5kOiBsaW5lYXItZ3JhZGllbnQoOTBkZWcsICNhODU1ZjcsICNlYzQ4OTkpOyAtd2Via2l0LWJhY2tncm91bmQtY2xpcDogdGV4dDsgY29sb3I6IHRyYW5zcGFyZW50OyBtYXJnaW4tYm90dG9tOiA2cHg7IH0KLnN1YiB7IHRleHQtYWxpZ246IGNlbnRlcjsgY29sb3I6IHZhcigtLW11dGVkKTsgZm9udC1zaXplOiAuODVyZW07IG1hcmdpbi1ib3R0b206IDIycHg7IH0KLmNhcmQgewogIGJhY2tncm91bmQ6IHZhcigtLWNhcmQpOyBib3JkZXI6IDFweCBzb2xpZCB2YXIoLS1saW5lKTsgYm9yZGVyLXJhZGl1czogMThweDsgcGFkZGluZzogMjBweCAxOHB4OwogIGJveC1zaGFkb3c6IDAgMTJweCA0MHB4IHJnYmEoMCwwLDAsLjQ1KTsKfQoudGFicyB7IGRpc3BsYXk6IGZsZXg7IGJhY2tncm91bmQ6ICMwZjBmMTQ7IGJvcmRlci1yYWRpdXM6IDk5OXB4OyBwYWRkaW5nOiA0cHg7IG1hcmdpbi1ib3R0b206IDE2cHg7IH0KLnRhYiB7IGZsZXg6IDE7IGJvcmRlcjogMDsgYmFja2dyb3VuZDogdHJhbnNwYXJlbnQ7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IGZvbnQtd2VpZ2h0OiA2MDA7IHBhZGRpbmc6IDEwcHg7IGJvcmRlci1yYWRpdXM6IDk5OXB4OyBjdXJzb3I6IHBvaW50ZXI7IGZvbnQtc2l6ZTogLjlyZW07IH0KLnRhYi5vbiB7IGJhY2tncm91bmQ6IGxpbmVhci1ncmFkaWVudCgxMzVkZWcsICNjYTEzYWQsICNjMDI2ZDMpOyBjb2xvcjogI2ZmZjsgfQouZmllbGQgeyBtYXJnaW4tYm90dG9tOiAxMnB4OyBwb3NpdGlvbjogcmVsYXRpdmU7IH0KaW5wdXQgewogIHdpZHRoOiAxMDAlOyBiYWNrZ3JvdW5kOiAjMGYwZjE0OyBib3JkZXI6IDFweCBzb2xpZCB2YXIoLS1saW5lKTsgYm9yZGVyLXJhZGl1czogMTJweDsKICBwYWRkaW5nOiAxNHB4IDE2cHg7IGNvbG9yOiB2YXIoLS10ZXh0KTsgZm9udC1zaXplOiAuOTVyZW07IG91dGxpbmU6IG5vbmU7Cn0KaW5wdXQ6Zm9jdXMgeyBib3JkZXItY29sb3I6IHJnYmEoMTY4LDg1LDI0NywuNTUpOyB9CmlucHV0OjpwbGFjZWhvbGRlciB7IGNvbG9yOiAjNmI3MjgwOyB9Ci5leWUgeyBwb3NpdGlvbjogYWJzb2x1dGU7IHJpZ2h0OiAxMnB4OyB0b3A6IDUwJTsgdHJhbnNmb3JtOiB0cmFuc2xhdGVZKC01MCUpOyBiYWNrZ3JvdW5kOiBub25lOyBib3JkZXI6IDA7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IGN1cnNvcjogcG9pbnRlcjsgZm9udC1zaXplOiAuOXJlbTsgfQouYnRuIHsKICB3aWR0aDogMTAwJTsgYm9yZGVyOiAwOyBib3JkZXItcmFkaXVzOiAxMnB4OyBwYWRkaW5nOiAxNHB4OyBtYXJnaW4tdG9wOiA2cHg7CiAgZm9udC13ZWlnaHQ6IDcwMDsgZm9udC1zaXplOiAuOTVyZW07IGN1cnNvcjogcG9pbnRlcjsKICBiYWNrZ3JvdW5kOiBsaW5lYXItZ3JhZGllbnQoMTM1ZGVnLCAjN2MzYWVkLCAjYzAyNmQzLCAjZWM0ODk5KTsgY29sb3I6ICNmZmY7CiAgYm94LXNoYWRvdzogMCA4cHggMjRweCByZ2JhKDE5MiwzOCwyMTEsLjMpOwp9Ci5lcnIgeyBjb2xvcjogI2Y4NzE3MTsgZm9udC1zaXplOiAuODJyZW07IHRleHQtYWxpZ246IGNlbnRlcjsgbWFyZ2luLXRvcDogMTJweDsgbWluLWhlaWdodDogMS4yZW07IH0KLmhpbnQgeyBjb2xvcjogdmFyKC0tbXV0ZWQpOyBmb250LXNpemU6IC43NXJlbTsgdGV4dC1hbGlnbjogY2VudGVyOyBtYXJnaW4tdG9wOiAxNHB4OyB9Cjwvc3R5bGU+CjwvaGVhZD4KPGJvZHk+CjxkaXYgY2xhc3M9IndyYXAiPgogIDxkaXYgY2xhc3M9ImJyYW5kIj5jbXAxIHBpY2tsZSB0b29sPC9kaXY+CiAgPGRpdiBjbGFzcz0ic3ViIj5TaWduIGluIHdpdGggcG93ZXJlZCBieSBjbXAxIHBpY2tsZSB0b29sPC9kaXY+CiAgPGRpdiBjbGFzcz0iY2FyZCI+CiAgICA8ZGl2IGNsYXNzPSJ0YWJzIj4KICAgICAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJ0YWIgb24iIGlkPSJ0YWJMIj5Mb2dpbjwvYnV0dG9uPgogICAgICA8YnV0dG9uIHR5cGU9ImJ1dHRvbiIgY2xhc3M9InRhYiIgaWQ9InRhYlIiPlJlZ2lzdGVyPC9idXR0b24+CiAgICA8L2Rpdj4KICAgIDxmb3JtIGlkPSJmb3JtIj4KICAgICAgPGRpdiBjbGFzcz0iZmllbGQiPjxpbnB1dCB0eXBlPSJlbWFpbCIgaWQ9ImVtYWlsIiBwbGFjZWhvbGRlcj0iRW1haWwiIHJlcXVpcmVkIGF1dG9jb21wbGV0ZT0idXNlcm5hbWUiLz48L2Rpdj4KICAgICAgPGRpdiBjbGFzcz0iZmllbGQiPgogICAgICAgIDxpbnB1dCB0eXBlPSJwYXNzd29yZCIgaWQ9InBhc3MiIHBsYWNlaG9sZGVyPSJQYXNzd29yZCIgcmVxdWlyZWQgYXV0b2NvbXBsZXRlPSJjdXJyZW50LXBhc3N3b3JkIi8+CiAgICAgICAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJleWUiIGlkPSJleWUiPlNob3c8L2J1dHRvbj4KICAgICAgPC9kaXY+CiAgICAgIDxidXR0b24gdHlwZT0ic3VibWl0IiBjbGFzcz0iYnRuIiBpZD0iZ28iPkxvZ2luPC9idXR0b24+CiAgICAgIDxkaXYgY2xhc3M9ImVyciIgaWQ9ImVyciI+PC9kaXY+CiAgICA8L2Zvcm0+CiAgPC9kaXY+CiAgPHAgaW50ZXJ2YWw9IjAiIGNsYXNzPSJoaW50Ij5PcGVuIHRoaXMgTWluaSBBcHAgZnJvbSB0aGUgVGVsZWdyYW0gYm90IMK3IE9wZW4gQXBwPC9wPgo8L2Rpdj4KPHNjcmlwdD4KY29uc3QgdGcgPSB3aW5kb3cuVGVsZWdyYW0gJiYgd2luZG93LlRlbGVncmFtLldlYkFwcDsKaWYgKHRnKSB7IHRyeSB7IHRnLnJlYWR5KCk7IHRnLmV4cGFuZCgpOyB0Zy5zZXRIZWFkZXJDb2xvcignIzBiMGIwZicpOyB0Zy5zZXRCYWNrZ3JvdW5kQ29sb3IoJyMwYjBiMGYnKTsgfSBjYXRjaChlKXt9IH0KbGV0IG1vZGUgPSAnbG9naW4nOwpkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgndGFiTCcpLm9uY2xpY2sgPSAoKSA9PiB7IG1vZGU9J2xvZ2luJzsgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3RhYkwnKS5jbGFzc0xpc3QuYWRkKCdvbicpOyBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgndGFiUicpLmNsYXNzTGlzdC5yZW1vdmUoJ29uJyk7IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdnbycpLnRleHRDb250ZW50PSdMb2dpbic7IH07CmRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0YWJSJykub25jbGljayA9ICgpID0+IHsgbW9kZT0ncmVnaXN0ZXInOyBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgndGFiUicpLmNsYXNzTGlzdC5hZGQoJ29uJyk7IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdnbycpLnRleHRDb250ZW50PSdSZWdpc3Rlcic7IH07CmRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdleWUnKS5vbmNsaWNrID0gKCkgPT4geyBjb25zdCBpPWRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdwYXNzJyk7IGkudHlwZSA9IGkudHlwZT09PSdwYXNzd29yZCc/J3RleHQnOicgcGFzc3dvcmQnOyB9OwpmdW5jdGlvbiB0Z1VzZXIoKSB7CiAgY29uc3QgaW5pdERhdGEgPSAodGcgJiYgdGcuaW5pdERhdGEpIHx8ICcnOwogIGxldCB0Z19pZD1udWxsLCB1c2VybmFtZT0nJywgZmlyc3RfbmFtZT0nJywgbGFzdF9uYW1lPScnOwogIGlmICh0ZyAmJiB0Zy5pbml0RGF0YVVuc2FmZSAmJiB0Zy5pbml0RGF0YVVuc2FmZS51c2VyKSB7CiAgICBjb25zdCB1ID0gdGcuaW5pdERhdGFVbnNhZmUudXNlcjsKICAgIHRnX2lkID0gdS5pZDsgdXNlcm5hbWUgPSB1LnVzZXJuYW1lfHwnJzsgZmlyc3RfbmFtZSA9IHUuZmlyc3RfbmFtZXx8Jyc7IGxhc3RfbmFtZSA9IHUubGFzdF9uYW1lfHwnJzsKICB9CiAgcmV0dXJuIHsgaW5pdERhdGEsIHRnX2lkLCB1c2VybmFtZSwgZmlyc3RfbmFtZSwgbGFzdF9uYW1lIH07Cn0KZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2Zvcm0nKS5vbnN1Ym1pdCA9IGFzeW5jIChlKSA9PiB7CiAgZS5wcmV2ZW50RGVmYXVsdCgpOwogIGNvbnN0IGVyciA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdlcnInKTsKICBjb25zdCBlbWFpbCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdlbWFpbCcpLnZhbHVlLnRyaW0oKTsKICBjb25zdCBwYXNzd29yZCA9IGRvY3VtZW50LmdldEVsZW1lbnRCUlkKCdwYXNzJykudmFsdWU7CiAgY29uc3QgdSA9IHRnVXNlcigpOwogIGlmICghdS5pbml0RGF0YSAmJiAhdS50Z19pZCkgfiBlcnIudGV4dENvbnRlbnQgPSAnT3BlbiBmcm9tIFRlbGVncmFtIGJvdCDihJIgT3BlbiBBcHAnOyByZXR1cm47IH0KICBlcnIudGV4dENvbnRlbnQgPSBtb2RlPT09J2xvZ2luJyA/ICdTaWduaW5nIGlu4oCmJyA6ICdDcmVhdGluZyBhY2NvdW504oCmJzsKICB0cnkgewogICAgY29uc3QgcmVzID0gYXdhaXQgZmV0Y2gobW9kZT09PSdsb2dpbic/Jy9hcGkvY3BtX2xvZ2luJzonL2FwaS9jcG1fcmVnaXN0ZXInLCB7CiAgICAgIG1ldGhvZDonUE9TVCcsIGhlYWRlcnM6eydDb250ZW50LVR5cGUnOidhcHBsaWNhdGlvbi9qc29uJ30sCiAgICAgIGJvZHk6IEpTT04uc3RyaW5naWZ5eyBlbWFpbCwgcGFzc3dvcmQsIC4uLnUgfSkKICAgIH0pOwogICAgY29uc3QgZGF0YSA9IGF3YWl0IHJlcy5qc29uKCk7CiAgICBpZiAoZGF0YS5vaykgbG9jYXRpb24uaHJlZiA9ICcvYXBwJzsKICAgIGVsc2UgZXJyLnRleHRDb250ZW50ID0gZGF0YS5lcnJvciB8fCAnRmFpbGVkJzsKICB9IGNhdGNoIChleCkgeyBlcnIudGV4dENvbnRlbnQgPSBTdHJpbmcoZXgpOyB9Cn07Cjwvc2NyaXB0Pgo8L2JvZHk+CjwvaHRtbD4K"""
_DASH_B64 = """PCFET0NUWVBFIGh0bWw+CjxodG1sIGxhbmc9ImVuIj4KPGhlYWQ+CjxtZXRhIGNoYXJzZXQ9InV0Zi04Ii8+CjxtZXRhIG5hbWU9InZpZXdwb3J0IiBjb250ZW50PSJ3aWR0aD1kZXZpY2Utd2lkdGgsIGluaXRpYWwtc2NhbGU9MSwgbWF4aW11bS1zY2FsZT0xLCB1c2VyLXNjYWxhYmxlPW5vIi8+Cjx0aXRsZT5jbXAxIHBpY2tsZSB0b29sPC90aXRsZT4KPHNjcmlwdCBzcmM9Imh0dHBzOi8vdGVsZWdyYW0ub3JnL2pzL3RlbGVncmFtLXdlYi1hcHAuanMiPjwvc2NyaXB0Pgo8c3R5bGU+Cjpyb290IHsKICAtLWJnOiAjMDcwOTBmOwogIC0tY2FyZDogIzEwMTMxYjsKICAtLWlubmVyOiAjMGIwZTE0OwogIC0tdGV4dDogI2YzZjZmYzsKICAtLW11dGVkOiAjOTRhMGI4OwogIC0tcmFpbmJvdzogbGluZWFyLWdyYWRpZW50KDkwZGVnLCAjZmYzYjZiLCAjZmY5YTI0LCAjZmZlNjAwLCAjMzllNThjLCAjMjhjOGZmLCAjNmM2M2ZmLCAjZDQ0ZGZmLCAjZmYzYjZiKTsKfQoqIHsgYm94LXNpemluZzogYm9yZGVyLWJveDsgbWFyZ2luOiAwOyBwYWRkaW5nOiAwOyB9CmJvZHkgewogIGZvbnQtZmFtaWx5OiAtYXBwbGUtc3lzdGVtLCBCbGlua01hY1N5c3RlbUZvbnQsICJTRiBQcm8gVGV4dCIsICJTZWdvZSBVSSIsIHN5c3RlbS11aSwgc2Fucy1zZXJpZjsKICBiYWNrZ3JvdW5kOgogICAgcmFkaWFsLWdyYWRpZW50KGNpcmNsZSBhdCA4NSUgNTUlLCByZ2JhKDQwLCAyMDAsIDI1NSwgMC4xNCksIHRyYW5zcGFyZW50IDQyJSksCiAgICByYWRpYWwtZ3JhZGllbnQoY2lyY2xlIGF0IDIwJSA4MCUsIHJnYmEoMjEyLCA3NywgMjU1LCAwLjE0KSwgdHJhbnNwYXJlbnQgNDUlKSwKICAgIHJhZGlhbC1ncmFkaWVudChlbGxpcHNlIGF0IHRvcCwgIzEzMWMyZSAwJSwgdmFyKC0tYmcpIDYwJSk7CiAgY29sb3I6IHZhcigtLXRleHQpOwogIG1pbi1oZWlnaHQ6IDEwMHZoOwogIHBhZGRpbmc6IDEycHggMTRweCA0OHB4Owp9Ci53cmFwIHsgbWF4LXdpZHRoOiA0NDBweDsgbWFyZ2luOiAwIGF1dG87IH0KCi8qIFJhaW5ib3cgYm9yZGVyIGhlbHBlciAqLwoucmItY2FyZCB7CiAgcG9zaXRpb246IHJlbGF0aXZlOwogIGJvcmRlci1yYWRpdXM6IDE4cHg7CiAgcGFkZGluZzogMS41cHg7CiAgYmFja2dyb3VuZDogdmFyKC0tcmFpbmJvdyk7CiAgYmFja2dyb3VuZC1zaXplOiAyNjAlIDI2MCU7CiAgYW5pbWF0aW9uOiByYlNoaWZ0IDdzIGxpbmVhciBpbmZpbml0ZTsKICBtYXJnaW4tYm90dG9tOiAxMnB4OwogIGJveC1zaGFkb3c6IDAgMTBweCAyOHB4IHJnYmEoMCwgMCwgMCwgMC40NSk7Cn0KLnJiLWNhcmQgPiAucmItYm9keSB7CiAgYmFja2dyb3VuZDogdmFyKC0tY2FyZCk7CiAgYm9yZGVyLXJhZGl1czogMTYuNXB4OwogIHBhZGRpbmc6IDE0cHg7Cn0KCi5yYi1idG4gewogIHBvc2l0aW9uOiByZWxhdGl2ZTsKICB3aWR0aDogMTAwJTsKICBib3JkZXI6IDA7CiAgYm9yZGVyLXJhZGl1czogMTVweDsKICBwYWRkaW5nOiAxLjVweDsKICBiYWNrZ3JvdW5kOiB2YXIoLS1yYWluYm93KTsKICBiYWNrZ3JvdW5kLXNpemU6IDI2MCUgMjYwJTsKICBhbmltYXRpb246IHJiU2hpZnQgN3MgbGluZWFyIGluZmluaXRlOwogIG1hcmdpbi1ib3R0b206IDEwcHg7CiAgY3Vyc29yOiBwb2ludGVyOwogIGRpc3BsYXk6IGJsb2NrOwogIHRleHQtYWxpZ246IGxlZnQ7CiAgYm94LXNoYWRvdzogMCA4cHggMjJweCByZ2JhKDAsIDAsIDAsIDAuMzUpOwogIHRyYW5zaXRpb246IHRyYW5zZm9ybSAwLjEycyBlYXNlLCBmaWx0ZXIgMC4xMnMgZWFzZTsKfQoucmItYnRuOmFjdGl2ZSB7IHRyYW5zZm9ybTogc2NhbGUoMC45ODgpOyBmaWx0ZXI6IGJyaWdodG5lc3MoMS4wOCk7IH0KLnJiLWJ0biA+IC5yYi1pbm5lciB7CiAgYmFja2dyb3VuZDogdmFyKC0tY2FyZCk7CiAgYm9yZGVyLXJhZGl1czogMTMuNXB4OwogIHBhZGRpbmc6IDExcHggMTRweDsKICBkaXNwbGF5OiBmbGV4OwogIGFsaWduLWl0ZW1zOiBjZW50ZXI7CiAgZ2FwOiAxMnB4OwogIGNvbG9yOiB2YXIoLS10ZXh0KTsKICBmb250LXNpemU6IDAuOTRyZW07CiAgZm9udC13ZWlnaHQ6IDYwMDsKfQoKLnJiLWNoaXAgewogIGJvcmRlcjogMDsKICBib3JkZXItcmFkaXVzOiAxMnB4OwogIHBhZGRpbmc6IDEuNXB4OwogIGJhY2tncm91bmQ6IHZhcigtLXJhaW5ib3cpOwogIGJhY2tncm91bmQtc2l6ZTogMjYwJSAyNjAlOwogIGFuaW1hdGlvbjogcmJTaGlmdCA3cyBsaW5lYXIgaW5maW5pdGU7CiAgY3Vyc29yOiBwb2ludGVyOwp9Ci5yYi1jaGlwID4gc3BhbiB7CiAgZGlzcGxheTogaW5saW5lLWZsZXg7CiAgYWxpZ24taXRlbXM6IGNlbnRlcjsKICBnYXA6IDZweDsKICBiYWNrZ3JvdW5kOiB2YXIoLS1jYXJkKTsKICBjb2xvcjogdmFyKC0tdGV4dCk7CiAgYm9yZGVyLXJhZGl1czogMTAuNXB4OwogIHBhZGRpbmc6IDdweCAxMXB4OwogIGZvbnQtc2l6ZTogMC43OHJlbTsKICBmb250LXdlaWdodDogNzAwOwp9CgpAa2V5ZnJhbWVzIHJiU2hpZnQgewogIDAlIHsgYmFja2dyb3VuZC1wb3NpdGlvbjogMCUgNTAlOyB9CiAgNTAlIHsgYmFja2dyb3VuZC1wb3NpdGlvbjogMTAwJSA1MCU7IH0KICAxMDAlIHsgYmFja2dyb3VuZC1wb3NpdGlvbjogMCUgNTAlOyB9Cn0KCi50b3AgewogIGRpc3BsYXk6IGZsZXg7CiAgYWxpZ24taXRlbXM6IGNlbnRlcjsKICBqdXN0aWZ5LWNvbnRlbnQ6IHNwYWNlLWJldHdlZW47CiAgZ2FwOiA4cHg7Cn0KLmJyYW5kIHsKICBmb250LXdlaWdodDogODAwOwogIGZvbnQtc2l6ZTogMC45OHJlbTsKICBsZXR0ZXItc3BhY2luZzogMC4wM2VtOwogIHRleHQtdHJhbnNmb3JtOiB1cHBlcmNhc2U7CiAgYmFja2dyb3VuZDogbGluZWFyLWdyYWRpZW50KDkwZGVnLCAjZmY2YjhiLCAjNGE5ZWZmLCAjMzllNThjLCAjZDQ0ZGZmKTsKICAtd2Via2l0LWJhY2tncm91bmQtY2xpcDogdGV4dDsKICBjb2xvcjogdHJhbnNwYXJlbnQ7Cn0KLnRvcC1hY3Rpb25zIHsgZGlzcGxheTogZmxleDsgYWxpZ24taXRlbXM6IGNlbnRlcjsgZ2FwOiA3cHg7IH0KCi5wcm9maWxlIHsgZGlzcGxheTogZmxleDsgZ2FwOiAxMnB4OyBhbGlnbi1pdGVtczogY2VudGVyOyB9Ci5hdiB7CiAgd2lkdGg6IDU0cHg7IGhlaWdodDogNTRweDsgYm9yZGVyLXJhZGl1czogNTAlOwogIGJhY2tncm91bmQ6IGxpbmVhci1ncmFkaWVudCgxMzVkZWcsICMxNmEzNGEsICMyOGM4ZmYpOwogIGRpc3BsYXk6IGZsZXg7IGFsaWduLWl0ZW1zOiBjZW50ZXI7IGp1c3RpZnktY29udGVudDogY2VudGVyOwogIGZvbnQtd2VpZ2h0OiA4MDA7IGZvbnQtc2l6ZTogMS4xcmVtOyBjb2xvcjogI2ZmZjsgZmxleC1zaHJpbms6IDA7IG92ZXJmbG93OiBoaWRkZW47Cn0KLmF2IGltZyB7IHdpZHRoOiAxMDAlOyBoZWlnaHQ6IDEwMCU7IG9iamVjdC1maXQ6IGNvdmVyOyB9Ci5uYW1lIHsgZm9udC13ZWlnaHQ6IDcwMDsgZm9udC1zaXplOiAxLjA2cmVtOyB9Ci5tZXRhIHsgY29sb3I6IHZhcigtLW11dGVkKTsgZm9udC1zaXplOiAwLjhyZW07IG1hcmdpbi10b3A6IDJweDsgfQouc3VibGluZSB7IGZvbnQtc2l6ZTogMC44MnJlbTsgbWFyZ2luLXRvcDogNHB4OyBjb2xvcjogIzM5ZTU4YzsgZm9udC13ZWlnaHQ6IDYwMDsgfQoKLmdyaWQyIHsKICBkaXNwbGF5OiBncmlkOwogIGdyaWQtdGVtcGxhdGUtY29sdW1uczogMWZyIDFmcjsKICBnYXA6IDlweDsKICBtYXJnaW4tdG9wOiAxMnB4Owp9Ci50aWxlIHsKICBiYWNrZ3JvdW5kOiB2YXIoLS1pbm5lcik7CiAgYm9yZGVyOiAxcHggc29saWQgcmdiYSgyNTUsIDI1NSwgMjU1LCAwLjA3KTsKICBib3JkZXItcmFkaXVzOiAxMnB4OwogIHBhZGRpbmc6IDEwcHggMTJweDsKfQoudGlsZSAuayB7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IGZvbnQtc2l6ZTogMC43MnJlbTsgbWFyZ2luLWJvdHRvbTogM3B4OyB9Ci50aWxlIC52IHsgZm9udC13ZWlnaHQ6IDcwMDsgZm9udC1zaXplOiAwLjkycmVtOyB3b3JkLWJyZWFrOiBicmVhay13b3JkOyB9Cgouc2VjIHsKICBmb250LXNpemU6IDAuNzJyZW07CiAgZm9udC13ZWlnaHQ6IDcwMDsKICB0ZXh0LXRyYW5zZm9ybTogdXBwZXJjYXNlOwogIGxldHRlci1zcGFjaW5nOiAwLjA3ZW07CiAgY29sb3I6IHZhcigtLW11dGVkKTsKICBtYXJnaW46IDE0cHggNHB4IDhweDsKfQouaWNvIHsKICB3aWR0aDogMzRweDsgaGVpZ2h0OiAzNHB4OyBib3JkZXItcmFkaXVzOiAxMHB4OwogIGJhY2tncm91bmQ6IGxpbmVhci1ncmFkaWVudCgxMzVkZWcsICMxMGI5ODEsICMwNTk2NjkpOwogIGRpc3BsYXk6IGZsZXg7IGFsaWduLWl0ZW1zOiBjZW50ZXI7IGp1c3RpZnktY29udGVudDogY2VudGVyOwogIGNvbG9yOiAjZmZmOyBmb250LXdlaWdodDogODAwOyBmb250LXNpemU6IDAuOTVyZW07IGZsZXgtc2hyaW5rOiAwOwp9CgoudG9hc3QgewogIHBvc2l0aW9uOiBmaXhlZDsgbGVmdDogMTRweDsgcmlnaHQ6IDE0cHg7IGJvdHRvbTogMTZweDsKICBtYXgtd2lkdGg6IDQ0MHB4OyBtYXJnaW46IDAgYXV0bzsKICBiYWNrZ3JvdW5kOiAjMTIxNzIyOwogIGJvcmRlcjogMXB4IHNvbGlkIHJnYmEoMjU1LCAyNTUsIDI1NSwgMC4xNik7CiAgYm9yZGVyLXJhZGl1czogMTJweDsgcGFkZGluZzogMTJweCAxNHB4OwogIGZvbnQtc2l6ZTogMC44NXJlbTsgdGV4dC1hbGlnbjogY2VudGVyOwogIGRpc3BsYXk6IG5vbmU7IHotaW5kZXg6IDUwOwogIGJveC1zaGFkb3c6IDAgMTBweCAzMHB4IHJnYmEoMCwgMCwgMCwgMC42KTsKfQoubW9kYWwtYmcgewogIHBvc2l0aW9uOiBmaXhlZDsgaW5zZXQ6IDA7IGJhY2tncm91bmQ6IHJnYmEoMCwgMCwgMCwgMC42NSk7CiAgZGlzcGxheTogbm9uZTsgYWxpZ24taXRlbXM6IGNlbnRlcjsganVzdGlmeS1jb250ZW50OiBjZW50ZXI7CiAgei1pbmRleDogNDA7IHBhZGRpbmc6IDE4cHg7Cn0KLm1vZGFsLWJnLnNob3cgeyBkaXNwbGF5OiBmbGV4OyB9Ci5tb2RhbC13cmFwIHsKICB3aWR0aDogMTAwJTsgbWF4LXdpZHRoOiAzNTBweDsKICBib3JkZXItcmFkaXVzOiAxOHB4OyBwYWRkaW5nOiAxLjVweDsKICBiYWNrZ3JvdW5kOiB2YXIoLS1yYWluYm93KTsKfQoubW9kYWwgewogIGJhY2tncm91bmQ6IHZhcigtLWNhcmQpOyBib3JkZXItcmFkaXVzOiAxNi41cHg7IHBhZGRpbmc6IDE4cHg7Cn0KLm1vZGFsIGgzIHsgbWFyZ2luLWJvdHRvbTogOHB4OyBmb250LXNpemU6IDFyZW07IH0KLm1vZGFsIGlucHV0IHsKICB3aWR0aDogMTAwJTsgbWFyZ2luOiA4cHggMDsgcGFkZGluZzogMTFweCAxMnB4OwogIGJvcmRlci1yYWRpdXM6IDEwcHg7IGJvcmRlcjogMXB4IHNvbGlkIHJnYmEoMjU1LDI1NSwyNTUsMC4xMik7CiAgYmFja2dyb3VuZDogdmFyKC0taW5uZXIpOyBjb2xvcjogI2ZmZjsgZm9udC1zaXplOiAwLjlyZW07Cn0KLm1vZGFsIC5tYnRuIHsKICB3aWR0aDogMTAwJTsgYm9yZGVyOiAwOyBib3JkZXItcmFkaXVzOiAxMHB4OyBwYWRkaW5nOiAxMXB4OwogIG1hcmdpbi10b3A6IDZweDsgZm9udC13ZWlnaHQ6IDcwMDsgY3Vyc29yOiBwb2ludGVyOwogIGJhY2tncm91bmQ6IGxpbmVhci1ncmFkaWVudCgxMzVkZWcsICMyZjZmZWQsICMxYTRkYjgpOyBjb2xvcjogI2ZmZjsKfQoubW9kYWwgLm1idG4uc2VjIHsKICBiYWNrZ3JvdW5kOiAjMTcxYzI4OyBjb2xvcjogdmFyKC0tdGV4dCk7CiAgYm9yZGVyOiAxcHggc29saWQgcmdiYSgyNTUsMjU1LDI1NSwwLjEpOwp9Cjwvc3R5bGU+CjwvaGVhZD4KPGJvZHk+CjxkaXYgY2xhc3M9IndyYXAiPgogIDxkaXYgY2xhc3M9InJiLWNhcmQiPgogICAgPGRpdiBjbGFzcz0icmItYm9keSB0b3AiPgogICAgICA8ZGl2IGNsYXNzPSJicmFuZCI+Y21wMSBwaWNrbGUgdG9vbDwvZGl2PgogICAgICA8ZGl2IGNsYXNzPSJ0b3AtYWN0aW9ucyI+CiAgICAgICAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1jaGlwIiBpZD0iYnRuUmVmcmVzaCI+PHNwYW4+4oa7IFN5bmM8L3NwYW4+PC9idXR0b24+CiAgICAgICAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1jaGlwIiBpZD0iYnRuT3V0Ij48c3Bhbj5FeGl0PC9zcGFuPjwvYnV0dG9uPgogICAgICA8L2Rpdj4KICAgIDwvZGl2PgogIDwvZGl2PgoKICA8ZGl2IGNsYXNzPSJyYi1jYXJkIj4KICAgIDxkaXYgY2xhc3M9InJiLWJvZHkiPgogICAgICA8ZGl2IGNsYXNzPSJwcm9maWxlIj4KICAgICAgICA8ZGl2IGNsYXNzPSJhdiIgaWQ9ImF2Ij5DUDwvZGl2PgogICAgICAgIDxkaXY+CiAgICAgICAgICA8ZGl2IGNsYXNzPSJuYW1lIiBpZD0idU5hbWUiPlBsYXllcjwvZGl2PgogICAgICAgICAgPGRpdiBjbGFzcz0ibWV0YSIgaWQ9InVNZXRhIj5AdXNlcm5hbWUgwrcgSUQg4oCUPC9kaXY+CiAgICAgICAgICA8ZGl2IGNsYXNzPSJzdWJsaW5lIiBpZD0idVN1YiI+Q2hlY2tpbmcgYWNjZXNz4oCmPC9kaXY+CiAgICAgICAgPC9kaXY+CiAgICAgIDwvZGl2PgogICAgICA8ZGl2IGNsYXNzPSJncmlkMiI+CiAgICAgICAgPGRpdiBjbGFzcz0idGlsZSI+PGRpdiBjbGFzcz0iayI+Q1BNIEFjY291bnQ8L2Rpdj48ZGl2IGNsYXNzPSJ2IiBpZD0iY3BtRW1haWwiPuKAlDwvZGl2PjwvZGl2PgogICAgICAgIDxkaXYgY2xhc3M9InRpbGUiPjxkaXYgY2xhc3M9ImsiPkNQTSBOYW1lPC9kaXY+PGRpdiBjbGFzcz0idiIgaWQ9ImNwbU5hbWUiPuKAlDwvZGl2PjwvZGl2PgogICAgICAgIDxkaXYgY2xhc3M9InRpbGUiPjxkaXYgY2xhc3M9ImsiPkNQTSBJRDwvZGl2PjxkaXYgY2xhc3M9InYiIGlkPSJjcG1JZCI+4oCUPC9kaXY+PC9kaXY+CiAgICAgICAgPGRpdiBjbGFzcz0idGlsZSI+PGRpdiBjbGFzcz0iayI+TW9uZXkgLyBDb2luczwvZGl2PjxkaXYgY2xhc3M9InYiIGlkPSJjcG1FY28iPuKAlDwvZGl2PjwvZGl2PgogICAgICA8L2Rpdj4KICAgIDwvZGl2PgogIDwvZGl2PgoKICA8ZGl2IGNsYXNzPSJzZWMiPkFjY291bnQ8L2Rpdj4KICA8YnV0dG9uIHR5cGU9ImJ1dHRvbiIgY2xhc3M9InJiLWJ0biIgb25jbGljaz0ib3BlblByb21wdCgnYWNjX25hbWUnLCdDaGFuZ2UgTmFtZScsJ0VudGVyIG5ldyBDUE0gbmFtZScpIj48c3BhbiBjbGFzcz0icmItaW5uZXIiPjxzcGFuIGNsYXNzPSJpY28iPuKcjjwvc3Bhbj48c3Bhbj5DaGFuZ2UgbmFtZTwvc3Bhbj48L3NwYW4+PC9idXR0b24+CiAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1idG4iIG9uY2xpY2s9Im9wZW5Qcm9tcHQoJ2FjY19yYWluYm93X25hbWUnLCdSYWluYm93IE5hbWUnLCdFbnRlciBuYW1lIGZvciByYWluYm93IEhFWCB0YWdzJykiPjxzcGFuIGNsYXNzPSJyYi1pbm5lciI+PHNwYW4gY2xhc3M9ImljbyI+8J+MiDwvc3Bhbj48c3Bhbj5SYWluYm93IE5hbWU8L3NwYW4+PC9zcGFuPjwvYnV0dG9uPgogIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0icmItYnRuIiBvbmNsaWNrPSJvcGVuUHJvbXB0KCdhY2NfY3VzdG9tX3JhaW5ib3dfbmFtZScsJ0N1c3RvbSBSYWluYm93IE5hbWUnLCdFbnRlciBjdXN0b20gcmFpbmJvdyBuYW1lJykiPjxzcGFuIGNsYXNzPSJyYi1pbm5lciI+PHNwYW4gY2xhc3M9ImljbyI+4pymPC9zcGFuPjxzcGFuPkN1c3RvbSBIRVggTmFtZSBTdHVkaW88L3NwYW4+PC9zcGFuPjwvYnV0dG9uPgogIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0icmItYnRuIiBvbmNsaWNrPSJvcGVuUHJvbXB0KCdhY2NfaWQnLCdDaGFuZ2UgSUQnLCdFbnRlciBuZXcgQ1BNIElEJykiPjxzcGFuIGNsYXNzPSJyYi1pbm5lciI+PHNwYW4gY2xhc3M9ImljbyI+8J+qqjwvc3Bhbj48c3Bhbj5DaGFuZ2UgSUQ8L3NwYW4+PC9zcGFuPjwvYnV0dG9uPgogIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0icmItYnRuIiBvbmNsaWNrPSJydW5BY3Rpb24oJ2FjY19yYWluYm93X2lkJykiPjxzcGFuIGNsYXNzPSJyYi1pbm5lciI+PHNwYW4gY2xhc3M9ImljbyI+8J+MiDwvc3Bhbj48c3Bhbj5SYWluYm93IEN1cnJlbnQgSUQ8L3NwYW4+PC9zcGFuPjwvYnV0dG9uPgogIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0icmItYnRuIiBvbmNsaWNrPSJvcGVuUHJvbXB0KCdhY2NfY3VzdG9tX3JhaW5ib3dfaWQnLCdDdXN0b20gUmFpbmJvdyBJRCcsJ0VudGVyIGN1c3RvbSByYWluYm93IElEJykiPjxzcGFuIGNsYXNzPSJyYi1pbm5lciI+PHNwYW4gY2xhc3M9ImljbyI+4pymPC9zcGFuPjxzcGFuPkN1c3RvbSBIRVggSUQgU3R1ZGlvPC9zcGFuPjwvc3Bhbj48L2J1dHRvbj4KICA8YnV0dG9uIHR5cGU9ImJ1dHRvbiIgY2xhc3M9InJiLWJ0biIgb25jbGljaz0icnVuQWN0aW9uKCdhY2NfcmFuaycpIj48c3BhbiBjbGFzcz0icmItaW5uZXIiPjxzcGFuIGNsYXNzPSJpY28iPuKYhTwvc3Bhbj48c3Bhbj5TZXQgTWF4IFJhbms8L3NwYW4+PC9zcGFuPjwvYnV0dG9uPgoKICA8ZGl2IGNsYXNzPSJzZWMiPkVjb25vbXkgJiBVbmxvY2tzPC9kaXY+CiAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1idG4iIG9uY2xpY2s9InJ1bkFjdGlvbignZWNvX21vbmV5JykiPjxzcGFuIGNsYXNzPSJyYi1pbm5lciI+PHNwYW4gY2xhc3M9ImljbyI+JDwvc3Bhbj48c3Bhbj5BZGQgNTAsMDAwLDAwMCBNb25leTwvc3Bhbj48L3NwYW4+PC9idXR0b24+CiAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1idG4iIG9uY2xpY2s9InJ1bkFjdGlvbignZWNvX2NvaW4nKSI+PHNwYW4gY2xhc3M9InJiLWlubmVyIj48c3BhbiBjbGFzcz0iaWNvIj7wn6qZPC9zcGFuPjxzcGFuPkFkZCA1MDAsMDAwIENvaW5zPC9zcGFuPjwvc3Bhbj48L2J1dHRvbj4KICA8YnV0dG9uIHR5cGU9ImJ1dHRvbiIgY2xhc3M9InJiLWJ0biIgb25jbGljaz0ib3BlblByb21wdCgnZWNvX21vbmV5X2MnLCdDdXN0b20gTW9uZXknLCdFbnRlciBtb25leSBhbW91bnQnKSI+PHNwYW4gY2xhc3M9InJiLWlubmVyIj48c3BhbiBjbGFzcz0iaWNvIj7wn5K1PC9zcGFuPjxzcGFuPkN1c3RvbSBNb25leTwvc3Bhbj48L3NwYW4+PC9idXR0b24+CiAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1idG4iIG9uY2xpY2s9Im9wZW5Qcm9tcHQoJ2Vjb19jb2luX2MnLCdDdXN0b20gQ29pbnMnLCdFbnRlciBjb2luIGFtb3VudCcpIj48c3BhbiBjbGFzcz0icmItaW5uZXIiPjxzcGFuIGNsYXNzPSJpY28iPuKXiDwvc3Bhbj48c3Bhbj5DdXN0b20gQ29pbnM8L3NwYW4+PC9zcGFuPjwvYnV0dG9uPgogIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0icmItYnRuIiBvbmNsaWNrPSJydW5BY3Rpb24oJ3VubF9hbGwnKSI+PHNwYW4gY2xhc3M9InJiLWlubmVyIj48c3BhbiBjbGFzcz0iaWNvIj7imqE8L3NwYW4+PHNwYW4+VW5sb2NrIEFsbCBGZWF0dXJlczwvc3Bhbj48L3NwYW4+PC9idXR0b24+CiAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1idG4iIG9uY2xpY2s9InJ1bkFjdGlvbigndW5sX3cxNicpIj48c3BhbiBjbGFzcz0icmItaW5uZXIiPjxzcGFuIGNsYXNzPSJpY28iPuKamTwvc3Bhbj48c3Bhbj5VbmxvY2sgVzE2IEVuZ2luZTwvc3Bhbj48L3NwYW4+PC9idXR0b24+CiAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJyYi1idG4iIG9uY2xpY2s9InJ1bkFjdGlvbigndW5sX3doZWVscycpIj48c3BhbiBjbGFzcz0icmItaW5uZXIiPjxzcGFuIGNsYXNzPSJpY28iPuKXjjwvc3Bhbj48c3Bhbj5VbmxvY2sgV2hlZWxzPC9zcGFuPjwvc3Bhbj48L2J1dHRvbj4KICA8YnV0dG9uIHR5cGU9ImJ1dHRvbiIgY2xhc3M9InJiLWJ0biIgb25jbGljaz0icnVuQWN0aW9uKCd1bmxfY2xvdGhlcycpIj48c3BhbiBjbGFzcz0icmItaW5uZXIiPjxzcGFuIGNsYXNzPSJpY28iPvCfkZU8L3NwYW4+PHNwYW4+VW5sb2NrIEFsbCBDbG90aGVzPC9zcGFuPjwvc3Bhbj48L2J1dHRvbj4KPC9kaXY+Cgo8ZGl2IGNsYXNzPSJ0b2FzdCIgaWQ9InRvYXN0Ij48L2Rpdj4KCjxkaXYgY2xhc3M9Im1vZGFsLWJnIiBpZD0ibW9kYWxCZyI+CiAgPGRpdiBjbGFzcz0ibW9kYWwtd3JhcCI+CiAgICA8ZGl2IGNsYXNzPSJtb2RhbCI+CiAgICAgIDxoMyBpZD0ibVRpdGxlIj5JbnB1dDwvaDM+CiAgICAgIDxpbnB1dCB0eXBlPSJ0ZXh0IiBpZD0ibUlucHV0IiBwbGFjZWhvbGRlcj0iIi8+CiAgICAgIDxidXR0b24gdHlwZT0iYnV0dG9uIiBjbGFzcz0ibWJ0biIgaWQ9Im1PayI+QXBwbHk8L2J1dHRvbj4KICAgICAgPGJ1dHRvbiB0eXBlPSJidXR0b24iIGNsYXNzPSJtYnRuIHNlYyIgaWQ9Im1DYW5jZWwiPkNhbmNlbDwvYnV0dG9uPgogICAgPC9kaXY+CiAgPC9kaXY+CjwvZGl2PgoKPHNjcmlwdD4KY29uc3QgdGcgPSB3aW5kb3cuVGVsZWdyYW0gJiYgd2luZG93LlRlbGVncmFtLldlYkFwcDsKaWYgKHRnKSB7IHRyeSB7IHRnLnJlYWR5KCk7IHRnLmV4cGFuZCgpOyB9IGNhdGNoKGUpe30gfQoKZnVuY3Rpb24gdG9hc3QobXNnKSB7CiAgY29uc3QgdCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0b2FzdCcpOwogIHQudGV4dENvbnRlbnQgPSBtc2cgfHwgJ0RvbmUnOwogIHQuc3R5bGUuZGlzcGxheSA9ICdibG9jayc7CiAgY2xlYXJUaW1lb3V0KHdpbmRvdy5fdHQpOwogIHdpbmRvdy5fdHQgPSBzZXRUaW1lb3V0KCgpID0+IHsgdC5zdHlsZS5kaXNwbGF5ID0gJ25vbmUnOyB9LCAzNDAwKTsKfQoKZnVuY3Rpb24gZ2V0VGdQYXlsb2FkKCkgewogIGNvbnN0IGluaXREYXRhID0gKHRnICYmIHRnLmluaXREYXRhKSB8fCAnJzsKICBjb25zdCB1ID0gKHRnICYmIHRnLmluaXREYXRhVW5zYWZlICYmIHRnLmluaXREYXRhVW5zYWZlLnVzZXIpIHx8IG51bGw7CiAgcmV0dXJuIHsKICAgIGluaXREYXRhLAogICAgdGdfaWQ6IHUgPyB1LmlkIDogbnVsbCwKICAgIHVzZXJuYW1lOiB1ID8gKHUudXNlcm5hbWUgfHwgJycpIDogJycsCiAgICBmaXJzdF9uYW1lOiB1ID8gKHUuZmlyc3RfbmFtZSB8fCAnJykgOiAnJywKICAgIGxhc3RfbmFtZTogdSA/ICh1Lmxhc3RfbmFtZSB8fCAnJykgOiAnJywKICAgIHBob3RvX3VybDogdSA/ICh1LnBob3RvX3VybCB8fCAnJykgOiAnJywKICB9Owp9CgpsZXQgcGVuZGluZ0FjdGlvbiA9IG51bGw7CmZ1bmN0aW9uIG9wZW5Qcm9tcHQoYWN0aW9uLCB0aXRsZSwgcGgpIHsKICBwZW5kaW5nQWN0aW9uID0gYWN0aW9uOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdtVGl0bGUnKS50ZXh0Q29udGVudCA9IHRpdGxlOwogIGNvbnN0IGlucCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdtSW5wdXQnKTsKICBpbnAudmFsdWUgPSAnJzsKICBpbnAucGxhY2Vob2xkZXIgPSBwaCB8fCAnJzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnbW9kYWxCZycpLmNsYXNzTGlzdC5hZGQoJ3Nob3cnKTsKICBzZXRUaW1lb3V0KCgpID0+IGlucC5mb2N1cygpLCA1MCk7Cn0KZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ21DYW5jZWwnKS5vbmNsaWNrID0gKCkgPT4gewogIHBlbmRpbmdBY3Rpb24gPSBudWxsOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdtb2RhbEJnJykuY2xhc3NMaXN0LnJlbW92ZSgnc2hvdycpOwp9Owpkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnbU9rJykub25jbGljayA9IGFzeW5jICgpID0+IHsKICBjb25zdCB2YWwgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnbUlucHV0JykudmFsdWU7CiAgY29uc3QgYWN0ID0gcGVuZGluZ0FjdGlvbjsKICBwZW5kaW5nQWN0aW9uID0gbnVsbDsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnbW9kYWxCZycpLmNsYXNzTGlzdC5yZW1vdmUoJ3Nob3cnKTsKICBpZiAoYWN0KSBhd2FpdCBydW5BY3Rpb24oYWN0LCB2YWwpOwp9OwoKYXN5bmMgZnVuY3Rpb24gcnVuQWN0aW9uKGFjdGlvbiwgdmFsdWUgPSBudWxsKSB7CiAgdG9hc3QoJ1J1bm5pbmfigKYnKTsKICB0cnkgewogICAgY29uc3QgcmVzID0gYXdhaXQgZmV0Y2goJy9hcGkvYWN0aW9uJywgewogICAgICBtZXRob2Q6ICdQT1NUJywKICAgICAgaGVhZGVyczogeydDb250ZW50LVR5cGUnOiAnYXBwbGljYXRpb24vanNvbid9LAogICAgICBib2R5OiBKU09OLnN0cmluZ2lmeSh7IC4uLmdldFRnUGF5bG9hZCgpLCBhY3Rpb24sIHZhbHVlIH0pLAogICAgfSk7CiAgICBjb25zdCBkYXRhID0gYXdhaXQgcmVzLmpzb24oKTsKICAgIHRvYXN0KGRhdGEubWVzc2FnZSB8fCBkYXRhLmVycm9yIHx8IChkYXRhLm9rID8gJ0RvbmUnIDogJ0ZhaWxlZCcpKTsKICAgIGlmIChkYXRhLm9rKSBhd2FpdCBsb2FkU2Vzc2lvbigpOwogIH0gY2F0Y2ggKGUpIHsKICAgIHRvYXN0KFN0cmluZyhlKSk7CiAgfQp9Cgphc3luYyBmdW5jdGlvbiBsb2FkTWUoKSB7CiAgY29uc3QgcCA9IGdldFRnUGF5bG9hZCgpOwogIGlmIChwLmZpcnN0X25hbWUpIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd1TmFtZScpLnRleHRDb250ZW50ID0gcC5maXJzdF9uYW1lOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd1TWV0YScpLnRleHRDb250ZW50ID0gYCR7cC51c2VybmFtZSA/ICdAJyArIHAudXNlcm5hbWUgOiAnQHVzZXInfSDCtyBJRCAke3AudGdfaWQgfHwgJ+KAlCd9YDsKICBpZiAocC5waG90b191cmwpIHsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhdicpLmlubmVySFRNTCA9IGA8aW1nIHNyYz0iJHtwLnBob3RvX3VybH0iIGFsdD0iIi8+YDsKICB9IGVsc2UgaWYgKHAuZmlyc3RfbmFtZSkgewogICAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2F2JykudGV4dENvbnRlbnQgPSBwLmZpcnN0X25hbWUuc2xpY2UoMCwgMikudG9VcHBlckNhc2UoKTsKICB9CiAgdHJ5IHsKICAgIGNvbnN0IHJlcyA9IGF3YWl0IGZldGNoKCcvYXBpL21lJywgewogICAgICBtZXRob2Q6ICdQT1NUJywKICAgICAgaGVhZGVyczogeydDb250ZW50LVR5cGUnOiAnYXBwbGljYXRpb24vanNvbid9LAogICAgICBib2R5OiBKU09OLnN0cmluZ2lmeShwKSwKICAgIH0pOwogICAgY29uc3QgZGF0YSA9IGF3YWl0IHJlcy5qc29uKCk7CiAgICBpZiAoZGF0YS5vayAmJiBkYXRhLnN1YnNjcmlwdGlvbikgewogICAgICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgndVN1YicpLnRleHRDb250ZW50ID0gYCR7ZGF0YS5zdWJzY3JpcHRpb24ucGxhbl9sYWJlbCB8fCAnQWN0aXZlJ30gwrcgJHtkYXRhLnN1YnNjcmlwdGlvbi5yZW1haW5pbmcgfHwgJyd9YDsKICAgIH0KICB9IGNhdGNoKGUpe30KfQoKYXN5bmMgZnVuY3Rpb24gbG9hZFNlc3Npb24oKSB7CiAgY29uc3QgcCA9IGdldFRnUGF5bG9hZCgpOwogIGlmICghcC50Z19pZCkgcmV0dXJuOwogIHRyeSB7CiAgICBjb25zdCByZXMgPSBhd2FpdCBmZXRjaChgL2FwaS9jcG1fc2Vzc2lvbj90Z19pZD0ke2VuY29kZVVSSUNvbXBvbmVudChwLnRnX2lkKX1gKTsKICAgIGNvbnN0IGRhdGEgPSBhd2FpdCByZXMuanNvbigpOwogICAgaWYgKGRhdGEub2spIHsKICAgICAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2NwbUVtYWlsJykudGV4dENvbnRlbnQgPSBkYXRhLmVtYWlsIHx8ICfigJQnOwogICAgICBjb25zdCBwciA9IGRhdGEucHJvZmlsZSB8fCB7fTsKICAgICAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2NwbU5hbWUnKS50ZXh0Q29udGVudCA9IHByLm5hbWUgfHwgJ+KAlCc7CiAgICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdjcG1JZCcpLnRleHRDb250ZW50ID0gcHIucGxheWVyX2lkIHx8IHByLmxvY2FsSUQgfHwgJ+KAlCc7CiAgICAgIGNvbnN0IG0gPSBwci5tb25leSAhPSBudWxsID8gTnVtYmVyKHByLm1vbmV5KS50b0xvY2FsZVN0cmluZygpIDogJ+KAlCc7CiAgICAgIGNvbnN0IGMgPSBwci5jb2luICE9IG51bGwgPyBOdW1iZXIocHIuY29pbikudG9Mb2NhbGVTdHJpbmcoKSA6ICfigJQnOwogICAgICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnY3BtRWNvJykudGV4dENvbnRlbnQgPSBgJHttfSAvICR7Y31gOwogICAgfQogIH0gY2F0Y2goZSl7fQp9Cgpkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnYnRuUmVmcmVzaCcpLm9uY2xpY2sgPSBhc3luYyAoKSA9PiB7CiAgYXdhaXQgbG9hZE1lKCk7CiAgYXdhaXQgbG9hZFNlc3Npb24oKTsKICB0b2FzdCgnU3luY2VkJyk7Cn07CmRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdidG5PdXQnKS5vbmNsaWNrID0gYXN5bmMgKCkgPT4gewogIGF3YWl0IGZldGNoKCcvYXBpL2NwbV9sb2dvdXQnLCB7CiAgICBtZXRob2Q6ICdQT1NUJywKICAgIGhlYWRlcnM6IHsnQ29udGVudC1UeXBlJzogJ2FwcGxpY2F0aW9uL2pzb24nfSwKICAgIGJvZHk6IEpTT04uc3RyaW5naWZ5KGdldFRnUGF5bG9hZCgpKSwKICB9KTsKICBsb2NhdGlvbi5ocmVmID0gJy9sb2dpbic7Cn07Cgpsb2FkTWUoKTsKbG9hZFNlc3Npb24oKTsKPC9zY3JpcHQ+CjwvYm9keT4KPC9odG1sPgo="""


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


load_admins()


FREE_CLONE_LIMIT = 0
NON_ADMIN_CLONE_COOLDOWN = 45 * 60  # 45 minutes in seconds
ADMIN_CLONE_COOLDOWN = 30 * 60     # 30 minutes in seconds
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
        return 1000
    if is_admin(tg_id):
        return 500
    if is_paid_sub(tg_id):
        return 300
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
    body = body or {}
    init_data = body.get("initData") or body.get("init_data") or ""
    user = validate_init_data(init_data) if init_data else None
    if user and user.get("id") is not None:
        return int(user["id"]), user
    tid = body.get("tg_id") or body.get("telegram_id")
    if tid is not None and str(tid).strip() != "":
        try:
            tid = int(tid)
            return tid, {
                "id": tid,
                "username": body.get("username") or "",
                "first_name": body.get("first_name") or "User",
                "last_name": body.get("last_name") or "",
                "photo_url": body.get("photo_url") or "",
            }
        except Exception:
            pass
    return None, None


def require_sub(tg_id):
    if is_admin(tg_id):
        return True
    if sub_status(tg_id).get("active"):
        return True
    if free_access_enabled():
        return True
    return False


# ---------- Flask ----------
flask_app = Flask(__name__)
flask_app.secret_key = os.environ.get("SECRET_KEY", "cmp1-pickle-tool")
_cpm_sessions = {}
_pending_receipt = {}  # tg_id -> plan_key

_jobs = {}
_job_lock = threading.Lock()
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
        try:
            target(*args, **kwargs)
            cur = job_get(jid) or {}
            if cur.get("status") == "running":
                job_set(jid, status="done", percent=100, message=cur.get("message") or "Done")
        except Exception as e:
            print("job", name, "error", e)
            job_set(jid, status="error", percent=100, message=str(e)[:200], error=str(e)[:200])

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
    if name == "dashboard.html":
        return base64.b64decode(_DASH_B64).decode("utf-8")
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
    return _html("dashboard.html"), 200, {"Content-Type": "text/html; charset=utf-8"}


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
    })


@flask_app.route("/api/cpm_login", methods=["POST"])
def api_cpm_login():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "Open from Telegram bot → Open App"}), 401
    email = (body.get("email") or "").strip()
    password = body.get("password") or ""
    try:
        from cpm1_core import nuker
        lr = nuker.login(email, password)
        if not lr.get("ok"):
            return jsonify({"ok": False, "error": lr.get("message", "login_failed")})
        uid_key = abs(hash("web_%s" % tg_id)) % (10**9)
        nuker.save_token(uid_key, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
        if not nuker.load(uid_key, force=True):
            seed = nuker.seed_blank_profile(lr["auth"], lr.get("firebase_uid", ""), email)
            nuker.save_token(uid_key, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
            if not nuker.load(uid_key, force=True) and seed.get("ok"):
                nuker.set_record(uid_key, {
                    "Name": "Player", "money": 25000, "coin": 0,
                    "localID": seed.get("localID") or "00000001",
                    "allData": '{"cars":[]}',
                }, email)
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
                return jsonify({"ok": False, "error": "Email already used — switch to Login"})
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
        uid_key = abs(hash("web_%s" % tg_id)) % (10**9)
        nuker.save_token(
            uid_key, auth, email, password,
            lr.get("refresh_token", ""), fuid,
        )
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
        note = "Account created"
        if seed.get("ok"):
            note = "Account created + profile ready"
        else:
            note = "Account created (profile seed pending — open game once, then re-login)"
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
    tg_id = request.args.get("tg_id", type=int)
    if not tg_id or tg_id not in _cpm_sessions:
        return jsonify({"ok": False})
    sess = _cpm_sessions[tg_id]
    profile = None
    try:
        from cpm1_core import nuker
        uid_key = sess.get("uid_key") or abs(hash("web_%s" % tg_id)) % (10**9)
        nuker.save_token(uid_key, sess["auth"], sess["email"], sess["password"], "", sess.get("fuid", ""))
        nuker.load(uid_key, force=True)
        info = nuker.get_account_info(uid_key)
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
    if not text:
        return None, "Text is required"
    if len(text) > 20:
        return None, "Text must be 20 characters or fewer"
    return "".join("[%s]%s" % (colors[i % len(colors)], ch) for i, ch in enumerate(text)), None


@flask_app.route("/api/action", methods=["POST"])
def api_action():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
    if not require_sub(tg_id):
        return jsonify({"ok": False, "error": "subscription_required"}), 403
    sess = _sess(tg_id)
    if not sess:
        return jsonify({"ok": False, "error": "login_required"})
    action = body.get("action") or ""
    value = body.get("value")
    try:
        from cpm1_core import nuker
        uid = sess.get("uid_key") or abs(hash("web_%s" % tg_id)) % (10**9)
        nuker.save_token(uid, sess["auth"], sess["email"], sess["password"], "", sess.get("fuid", ""))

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
            "acc_rank": lambda: nuker.set_rank(uid),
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
            "unl_clothes": lambda: nuker.unlock_all_clothes(uid),
            "unl_all": lambda: nuker.unlock_all_features(uid),
            "acc_name": lambda: nuker.change_player_name(uid, str(value or "")),
            "acc_id": lambda: nuker.change_player_id(uid, str(value or "")),
        }
        if action == "acc_email":
            return jsonify({"ok": True, "message": "Email change: use game settings / admin tools"})
        if action == "acc_pass":
            return jsonify({"ok": True, "message": "Password change requested (handle via Firebase if configured)"})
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
            email, password = sess["email"], sess["password"]
            raw = str(value or "")
            parts = [p.strip() for p in raw.split("|")]
            if len(parts) >= 3:
                sp, tp, cid = parts[0], parts[1], parts[2]
                if ":" not in sp or ":" not in tp or not cid:
                    return jsonify({"ok": False, "error": "need source email:password | target email:password | car ID"})
            elif len(parts) == 2:
                sp, cid = parts[0], parts[1]
                tp = "%s:%s" % (email, password)
            else:
                return jsonify({"ok": False, "error": "need source email:password | target email:password | car ID"})
            if not str(cid).strip().isdigit():
                return jsonify({"ok": False, "error": "Car ID must be a number"})
            def work_v1():
                se, spa = sp.split(":", 1) if ":" in sp else (sp, "")
                te, tpa = tp.split(":", 1) if ":" in tp else (tp, "")
                from cpm1_clone import copy_car_vinyl_single
                res = copy_car_vinyl_single(se, spa, te, tpa, cid)
                _send_tg(tg_id, "%s Vinyl single: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("vinyl_one", work_v1)
            return jsonify({"ok": True, "message": "Vinyl single started — result on Telegram"})
        if action == "vinyl_all":
            email, password = sess["email"], sess["password"]
            raw = str(value or "")
            if "|" in raw:
                sp, tp = raw.split("|", 1)
            else:
                sp, tp = raw, "%s:%s" % (email, password)
            if ":" not in sp or ":" not in tp:
                return jsonify({"ok": False, "error": "need source email:password | target email:password"})
            def work_va():
                se, spa = sp.split(":", 1)
                te, tpa = tp.split(":", 1) if ":" in tp else (email, password)
                from cpm1_clone import copy_car_vinyl_all
                res = copy_car_vinyl_all(se, spa, te, tpa)
                _send_tg(tg_id, "%s Vinyl all: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("vinyl_all", work_va)
            return jsonify({"ok": True, "message": "Vinyl all cars started — result on Telegram"})
        if action == "car_one":
            email, password = sess["email"], sess["password"]
            raw = str(value or "")
            parts = [p.strip() for p in raw.split("|")]
            if len(parts) >= 3:
                sp, tp, cid = parts[0], parts[1], parts[2]
                if ":" not in sp or ":" not in tp or not cid:
                    return jsonify({"ok": False, "error": "need source email:password | target email:password | car ID"})
            elif len(parts) == 2:
                sp, cid = parts[0], parts[1]
                tp = "%s:%s" % (email, password)
            else:
                return jsonify({"ok": False, "error": "need source email:password | target email:password | car ID"})
            if not str(cid).strip().isdigit():
                return jsonify({"ok": False, "error": "Car ID must be a number"})
            def work_c1():
                se, spa = sp.split(":", 1) if ":" in sp else (sp, "")
                te, tpa = tp.split(":", 1) if ":" in tp else (tp, "")
                from cpm1_clone import clone_single_car
                res = clone_single_car(se, spa, te, tpa, cid)
                _send_tg(tg_id, "%s Clone car: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("car_one", work_c1)
            return jsonify({"ok": True, "message": "Clone single car started — result on Telegram"})
        if action == "car_all":
            email, password = sess["email"], sess["password"]
            raw = str(value or "")
            if "|" in raw:
                sp, tp = raw.split("|", 1)
            else:
                sp, tp = raw, "%s:%s" % (email, password)
            if ":" not in sp or ":" not in tp:
                return jsonify({"ok": False, "error": "need source email:password | target email:password"})
            def work_ca():
                se, spa = sp.split(":", 1)
                te, tpa = tp.split(":", 1) if ":" in tp else (email, password)
                from cpm1_clone import clone_all_cars
                res = clone_all_cars(se, spa, te, tpa)
                _send_tg(tg_id, "%s Clone cars: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("car_all", work_ca)
            return jsonify({"ok": True, "message": "Clone all cars started — result on Telegram"})
        if action == "plate_copy":
            email, password = sess["email"], sess["password"]
            raw = str(value or "")
            if "|" in raw:
                sp, tp = raw.split("|", 1)
            else:
                sp, tp = raw, "%s:%s" % (email, password)
            if ":" not in sp or ":" not in tp:
                return jsonify({"ok": False, "error": "need source email:password | target email:password"})
            def work_pc():
                se, spa = sp.split(":", 1)
                te, tpa = tp.split(":", 1) if ":" in tp else (email, password)
                from cpm1_clone import copy_plates_from_account
                res = copy_plates_from_account(se, spa, te, tpa)
                _send_tg(tg_id, "%s Copy plates: %s" % ("✅" if res.get("ok") else "❌", res.get("message", "")))
            start_job("plate_copy", work_pc)
            return jsonify({"ok": True, "message": "Copy plates started — result on Telegram"})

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
        return jsonify({"ok": ok, "message": msg})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:150]})


def _send_tg(tg_id, text):
    if not bot:
        return
    try:
        text = str(text)
        while text:
            bot.send_message(int(tg_id), text[:3500], parse_mode="HTML")
            text = text[3500:]
    except Exception as e:
        print("send_tg", e)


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
    return jsonify({
        "ok": False,
        "error": "payments_disabled",
        "message": "Payments are off. Send your Telegram ID (%s) to admin for %s." % (tg_id, p["label"]),
        "plan": plan,
    })


@flask_app.route("/api/clone", methods=["POST"])
def api_clone():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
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

    jid = _new_job_id()

    def work():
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


@flask_app.route("/api/bulk_clone", methods=["POST"])
def api_bulk_clone():
    body = request.get_json(silent=True) or {}
    tg_id, _ = resolve_tg(body)
    if not tg_id:
        return jsonify({"ok": False, "error": "telegram_required"}), 401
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
        def on_progress(i, total, msg, pct=None):
            if pct is None:
                pct = int(100 * int(i) / max(1, int(total)))
            job_set(jid, percent=int(pct), message=str(msg), status="running", done=int(i), total=int(total))

        try:
            from cpm1_clone import web_bulk_clone
            res = web_bulk_clone(src_email, src_pass, count, progress_cb=on_progress, workers=10, max_limit=lim)
            accounts = res.get("accounts") or []
            job_set(jid, status="done" if res.get("ok") else "error", percent=100,
                    message=res.get("message", "Done"), result={"count": len(accounts), "complete": res.get("complete_n", 0), "failed": res.get("failed_n", 0)})
            account_rows = [
                "%s | %s" % (item.get("credentials", ""), "COMPLETE" if item.get("complete") else "NEEDS ATTENTION")
                for item in (res.get("account_details") or [])
            ]
            lines = ["cmp1 pickle tool bulk clone", "Source: " + src_email, res.get("message", "Done"), "NOT copied: friends", ""] + account_rows
            bio = io.BytesIO("\n".join(lines).encode("utf-8"))
            bio.name = "bulk_clone_%d.txt" % len(accounts)
            try:
                bot.send_document(int(tg_id), bio, caption=str(res.get("message") or ("Bulk clone · %d accounts" % len(accounts)))[:1024])
            except Exception as e:
                _send_tg(tg_id, "%s\n%s" % (res.get("message", "Done"), "\n".join(account_rows[:20])))
                print("bulk send", e)
        except Exception as e:
            job_set(jid, status="error", percent=100, message=str(e)[:200], error=str(e)[:200])
            _send_tg(tg_id, "❌ Bulk clone error: %s" % str(e)[:200])

    set_last_clone(tg_id)
    start_job("bulk_clone", work, job_id=jid)
    _send_tg(tg_id, "⏳ Bulk clone (%d) running on server.\nYou can close the Mini App — file will still be sent here when done." % count)
    return jsonify({"ok": True, "job_id": jid, "message": "Bulk clone started", "count": count})


# ---------- Bot launcher (inline keyboards) ----------
def start_text(user):
    if is_owner(user.id):
        sub = "👑 Owner · Unlimited (No cooldown · 1,000 limit)"
    elif is_admin(user.id):
        sub = "🛡️ Admin · Unlimited (30 min cooldown · 500 limit)"
    else:
        st = sub_status(user.id)
        if st.get("active"):
            sub = "✅ %s · %s" % (st.get("plan_label"), st.get("remaining"))
        else:
            sub = "❌ Not added yet (send your ID to admin)"
    return (
        "<b>cmp1 pickle tool</b>\n"
        "━━━━━━━━━━━━━━━━\n"
        "👤 %s\n"
        "🆔 <code>%s</code>\n"
        "📱 @%s\n"
        "━━━━━━━━━━━━━━━━\n"
        "📦 %s\n"
        "━━━━━━━━━━━━━━━━\n"
        "Features run in the <b>Mini App</b>.\n"
        "Payments & free access are off — ask admin to add your ID."
    ) % (user.first_name or "User", user.id, user.username or "—", sub)


def webapp_kb(tg_id: int | None = None):
    """Main /start inline keyboard."""
    kb = types.InlineKeyboardMarkup(row_width=1)
    url = (WEBAPP_URL or "").rstrip("/") + "/login"
    if url.startswith("http"):
        kb.add(types.InlineKeyboardButton("🚀 Open App", web_app=types.WebAppInfo(url=url)))
    if tg_id is not None and is_admin(tg_id):
        kb.row(
            types.InlineKeyboardButton("📊 My Status", callback_data="my_status"),
            types.InlineKeyboardButton("👑 Overseer Panel", callback_data="ov_panel"),
        )
    else:
        kb.row(
            types.InlineKeyboardButton("📊 My Status", callback_data="my_status"),
        )
    return kb


def plans_kb():
    kb = types.InlineKeyboardMarkup()
    for key, p in PLANS.items():
        kb.add(types.InlineKeyboardButton(
            "%s (Admin ID Add)" % p["label"],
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

    def cb_buy_sub(call):
        bot.answer_callback_query(call.id)
        try:
            bot.edit_message_text(
                "<b>Plans</b>\nPayments are off. Contact admin with your Telegram ID to be added.",
                call.message.chat.id,
                call.message.message_id,
                reply_markup=plans_kb(),
                parse_mode="HTML",
            )
        except Exception:
            bot.send_message(call.message.chat.id, "Plans", reply_markup=plans_kb())

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("plan_"))
    def cb_plan(call):
        key = call.data.replace("plan_", "", 1)
        plan = PLANS.get(key)
        bot.answer_callback_query(call.id)
        if not plan:
            return
        text = (
            "<b>Plan: %s</b>\n\n"
            "Payments & Stars are currently disabled.\n"
            "Send your Telegram ID (<code>%s</code>) to admin to be added manually."
        ) % (plan["label"], call.from_user.id)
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
            "⏱ Cooldowns: Owner = None (1,000 limit) · Admin = 30 min · Non-admin = 45 min"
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
        if not is_admin(uid):
            bot.answer_callback_query(call.id, "Admin only", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        data = call.data
        chat_id = call.message.chat.id
        msg_id = call.message.message_id

        if data == "ov_panel":
            _ov_states.pop(uid, None)
            _send_or_edit_ov(chat_id, msg_id, _ov_dashboard_text(uid), _ov_main_kb(uid))
            return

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
            bot.answer_pre_checkout_query(query.id, ok=False, error_message="Stars payments are currently disabled.")
        except Exception as e:
            print("pre_checkout", e)

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("stars_"))
    def cb_stars(call):
        bot.answer_callback_query(call.id, "Stars payments are disabled.", show_alert=True)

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
