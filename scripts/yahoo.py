"""Polite access to Yahoo Finance. Import `yf` from here, never from yfinance directly.

- At most one request per MIN_INTERVAL seconds, shared by every script running on this machine.
- If Yahoo answers "too many requests", stop at once and refuse to call it again for COOLDOWN.
- No login, so there is no account that could be banned.
"""
import fcntl
import sys
import time
from pathlib import Path

import yfinance as yf
from curl_cffi import requests as curl_requests

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MIN_INTERVAL = 1.0
COOLDOWN = 60 * 60

DATA_DIR.mkdir(exist_ok=True)
_last = DATA_DIR / ".yahoo_last_request"
_blocked = DATA_DIR / ".yahoo_cooldown"


def _age(path):
    return time.time() - path.stat().st_mtime if path.exists() else float("inf")


def _check_cooldown():
    if (left := COOLDOWN - _age(_blocked)) > 0:
        sys.exit(f"Yahoo rate limit hit earlier. Paused for {left / 60:.0f} more minutes to avoid a block. "
                 "Do not work around this; try again later.")


_original_request = curl_requests.Session.request


def _polite_request(self, *args, **kwargs):
    _check_cooldown()
    with open(DATA_DIR / ".yahoo_lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        time.sleep(max(0.0, MIN_INTERVAL - max(0.0, _age(_last))))
        _last.touch()
    response = _original_request(self, *args, **kwargs)
    if response.status_code == 429:
        _blocked.touch()
        _check_cooldown()  # exits; SystemExit is not swallowed by `except Exception`
    return response


curl_requests.Session.request = _polite_request


def is_fresh(path, minutes):
    return _age(path) < minutes * 60
