"""Pure helpers: parse departure times and choose the closest bus. No browser needed."""
import re
from datetime import datetime

TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(AM|PM|am|pm)?\b")


def to_minutes(h, m, ap=None):
    h, m = int(h), int(m)
    if ap:
        ap = ap.upper()
        if ap == "PM" and h != 12:
            h += 12
        if ap == "AM" and h == 12:
            h = 0
    return (h % 24) * 60 + m


def first_time(text):
    """First clock time in a bus card's text (the departure time)."""
    m = TIME_RE.search(text or "")
    return to_minutes(*m.groups()) if m else None


def parse_hhmm(s):
    h, m = s.split(":")
    return to_minutes(h, m)


def diff(a, b):
    d = abs(a - b) % 1440
    return min(d, 1440 - d)  # wraps around midnight


def pick_bus(texts, target_hhmm, tolerance_min=60):
    """Return index of the card whose departure is nearest target within tolerance, else None."""
    target = parse_hhmm(target_hhmm)
    best, best_d = None, None
    for i, t in enumerate(texts):
        dep = first_time(t)
        if dep is None:
            continue
        d = diff(dep, target)
        if d <= tolerance_min and (best_d is None or d < best_d):
            best, best_d = i, d
    return best
