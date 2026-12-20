"""Drives a visible Chromium window through the VRL booking flow, tuned to the real pages
(screenshots of: results -> View Seats -> seat map -> Next -> boarding/dropping -> Continue ->
customer_info -> Proceed -> customer_info_final -> Pay -> Juspay -> Generate QR Code).

It stops at the QR code. YOU scan it with your UPI app and pay.
If any step can't be done automatically, it saves debug/ files and waits for you to do that
step by hand; click 'Resume' in the web UI afterwards.
"""
import re
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from picker import pick_bus

BASE = "https://www.vrlbus.in"
DEBUG = Path(__file__).parent / "debug"
PROFILE = Path(__file__).parent / "profile"

# JS: from a "View Seats" button, climb to the bus card (first ancestor containing a clock time + price/seat text).
CARD_JS = """el => { let n = el;
  while (n.parentElement) { n = n.parentElement;
    const t = n.innerText || '';
    if (/\\d{1,2}:\\d{2}\\s*(AM|PM)/i.test(t) && /Seats? Available/i.test(t) && t.length > 80) return n; }
  return el; }"""


def slug(city):
    return re.sub(r"[^a-z0-9]+", "-", city.strip().lower()).strip("-")


def shot(page, name):
    DEBUG.mkdir(exist_ok=True)
    try:
        page.screenshot(path=str(DEBUG / f"{name}.png"), full_page=True)
        (DEBUG / f"{name}.html").write_text(page.content())
    except Exception:
        pass


class StepFailed(Exception):
    pass


AUTO = {"on": False}      # True in retry-loop mode: no human help is awaited, a failed step just fails the attempt
NOTIFIED = {"seat": False}


def nap(secs, cancelled):
    """Interruptible sleep. Returns False if Stop was pressed meanwhile."""
    end = time.time() + secs
    while time.time() < end:
        if cancelled():
            return False
        time.sleep(0.5)
    return True


def assist(page, log, step, why, cancelled):
    shot(page, step)
    if AUTO["on"]:
        raise StepFailed(f"{step}: {why}")
    log(f"[manual] {step}: {why}. Do this step yourself in the browser, then click 'Resume' (waits 5 min).")
    from state import wait_resume
    wait_resume(cancelled, timeout=300)
    log(f"[manual] resuming after {step}")


def click_btn(scope, pattern, exact=False, timeout=5000, log=None):
    """Click a button/link whose text matches: normal, then forced, then JS click."""
    rx = re.compile(rf"^\s*{pattern}\s*$" if exact else pattern, re.I)
    for getter in (lambda: scope.get_by_role("button", name=rx), lambda: scope.get_by_text(rx)):
        loc = getter()
        try:
            n = loc.count()
        except Exception:
            continue
        for i in range(n):
            el = loc.nth(i)
            try:
                if not el.is_visible():
                    continue
            except Exception:
                continue
            for how in ("normal", "force", "js"):
                try:
                    if how == "normal":
                        el.click(timeout=timeout)
                    elif how == "force":
                        el.click(timeout=2000, force=True)
                    else:
                        el.evaluate("e => e.click()")
                    if log: log(f"Clicked '{pattern}' ({how})")
                    return True
                except Exception as e:
                    if log: log(f"  '{pattern}' via {how} failed: {str(e).splitlines()[0][:80]}")
    return False


RADIO_STATE_JS = """e => { let n = e;
  for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
    const r = n.querySelector && n.querySelector('input[type=radio]');
    if (r) return r.checked; }
  return null; }"""
RADIO_CLICK_JS = """e => { let n = e;
  for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
    const r = n.querySelector && n.querySelector('input[type=radio]');
    if (r) { r.click(); r.dispatchEvent(new Event('change', {bubbles: true})); return true; } }
  e.click(); return false; }"""


# True only for text inside the open bus card's boarding/dropping panel (the smallest ancestor holding
# both BACK and CONTINUE buttons), never the left-hand Pickup/Dropping *filter* sidebar.
IN_PANEL_JS = """e => { let n = e;
  while (n) { const t = n.innerText || '';
    if (/continue/i.test(t) && /\\bback\\b/i.test(t)) return !/pickup place|amenities/i.test(t);
    n = n.parentElement; }
  return false; }"""


def choose_point(page, want, log, label):
    """Click the boarding/dropping row containing `want`; accept only when its radio is verifiably checked."""
    matches = page.get_by_text(re.compile(re.escape(want), re.I))
    weak = None
    for i in range(matches.count()):
        m = matches.nth(i)
        try:
            if not m.is_visible() or not m.evaluate(IN_PANEL_JS):
                continue
            m.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            continue
        for how in ("radio-js", "text", "force"):
            try:
                if how == "radio-js":
                    if not m.evaluate(RADIO_CLICK_JS):
                        continue          # no radio near this text; it's not a row
                elif how == "text":
                    m.click(timeout=3000)
                else:
                    m.click(timeout=3000, force=True)
                page.wait_for_timeout(500)
                state = m.evaluate(RADIO_STATE_JS)
                if state is True:
                    log(f"Chose {label}: {want} ({how}, checked=True)")
                    return True
                if state is None and weak is None:
                    weak = (m, how)
                log(f"  {label} via {how}: checked={state}")
            except Exception as e:
                log(f"  {label} via {how} failed: {str(e).splitlines()[0][:90]}")
    if weak:
        log(f"Chose {label}: {want} ({weak[1]}, UNVERIFIED - check the browser)")
        return True
    return False


POPUP_SEL = ".popupclose, .MuiDialog-root [class*='close' i], .MuiDialog-root [aria-label*='close' i]"


def dismiss_popups(page, log, wait_ms=0):
    """Close promo dialogs (e.g. '15% Discount applied') that cover the page. Waits up to wait_ms for one to appear."""
    end = time.time() + wait_ms / 1000
    closed = False
    while True:
        loc = page.locator(POPUP_SEL)
        for i in range(loc.count()):
            el = loc.nth(i)
            try:
                if not el.is_visible():
                    continue
                try:
                    el.click(timeout=2000)
                except Exception:
                    el.click(timeout=2000, force=True)
                log("Closed a popup")
                closed = True
                page.wait_for_timeout(700)
            except Exception:
                pass
        if closed or time.time() >= end:
            return closed
        page.wait_for_timeout(300)


def seat_state(page, label):
    """'available' / 'booked' / None (seat not on page or markup unrecognised)."""
    icon = page.locator("div.seat-icon").filter(has=page.locator("span.seat", has_text=re.compile(rf"^\s*{re.escape(label)}\s*$")))
    if icon.count() == 0:
        return None
    cls = icon.first.get_attribute("class") or ""
    if "seat_available" in cls:
        return "available"
    if "seat_reserved" in cls or "booked" in cls or "sold" in cls or "ladies" in cls or "female" in cls:
        return "booked"
    return None


def notify_mac(title, msg):
    import subprocess, sys
    if sys.platform == "darwin":
        try:
            subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "{title}" sound name "Glass"'], timeout=5)
        except Exception:
            pass


def view_seat_buttons(page):
    return page.get_by_text(re.compile(r"^\s*view seats\s*$", re.I))


def run(p, log, cancelled):
    url = f"{BASE}/vrl-bus-from-{slug(p['from'])}-to-{slug(p['to'])}"
    loop = bool(p.get("loop"))
    hold = max(1, int(p.get("hold_minutes") or 10))
    AUTO["on"] = loop
    NOTIFIED["seat"] = False
    PROFILE.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(PROFILE), headless=False, viewport={"width": 1280, "height": 900})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.on("dialog", lambda d: d.accept())    # 'leave site?' prompts when we restart from the payment page
        attempt = 0
        try:
            while True:
                attempt += 1
                if loop:
                    log(f"=== Attempt {attempt} ===")
                if page.is_closed():
                    page = ctx.new_page(); page.on("dialog", lambda d: d.accept())
                try:
                    out = run_once(page, p, log, cancelled, url, loop)
                except StepFailed as e:
                    out = "failed"; log(f"Attempt failed at step {e}")
                except Exception as e:
                    out = "error"; log(f"ERROR: {str(e).splitlines()[0][:160]}")
                if cancelled() or out == "cancelled":
                    log("Stopped by user."); break
                if not loop:
                    if out == "qr":          # single run: leave the QR open until Stop / window closed
                        while not cancelled():
                            try:
                                if page.is_closed(): break
                                page.wait_for_timeout(1000)
                            except Exception:
                                break
                    break
                # ---- retry loop ----
                if out == "qr":
                    total = hold * 60 + 15      # small margin so the old hold has expired
                    log(f"Seat held. Waiting {hold} min for the hold to expire, then trying again (press Stop to end).")
                    left, start_url = total, page.url
                    while left > 0:
                        if not nap(min(60, left), cancelled):
                            break
                        left -= 60
                        if left > 0:
                            log(f"  retrying in ~{max(1, round(left / 60))} min")
                    if page.url != start_url and "juspay" not in page.url:
                        log("  note: the payment page was left (payment done, cancelled or expired).")
                elif out == "seat_booked":
                    log("Seat is booked right now; will check again in 45s (it may free up when someone's hold expires).")
                    nap(45, cancelled)
                else:
                    log("Retrying in 30s.")
                    nap(30, cancelled)
                if cancelled():
                    log("Stopped by user."); break
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def run_once(page, p, log, cancelled, url, loop):
    log(f"Opening {url}")
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    dismiss_popups(page, log)
    shot(page, "01_landing")

    # 1. Search (skipped if bus list is already showing, as it was when you tested)
    if view_seat_buttons(page).count() == 0:
        log(f"Setting date {p['date']} and searching")
        ok = False
        try:
            page.locator("input[type='date'], input[placeholder*='date' i], input[name*='date' i]").first.fill(p["date"], timeout=4000)
            ok = click_btn(page, r"search|show buses|find buses")
        except Exception:
            pass
        if not ok:
            assist(page, log, "02_search", "could not set date / press Search", cancelled)
        page.wait_for_timeout(3000)
    else:
        log("Bus list already visible; skipping search form.")

    # 2. Find the bus card (name keyword + departure time), watching/refreshing if asked
    deadline = time.time() + p.get("watch_minutes", 0) * 60
    idx = None
    while True:
        if cancelled():
            log("Cancelled."); return "cancelled"
        btns = view_seat_buttons(page)
        n = btns.count()
        cards = [btns.nth(i).evaluate_handle(CARD_JS) for i in range(n)]
        texts = [c.evaluate("e => e.innerText") for c in cards]
        kw = p.get("bus_name", "").strip().lower()
        cand = [t if (not kw or kw in t.lower()) else "" for t in texts]
        idx = pick_bus(cand, p["time"], p["tolerance"])
        log(f"{n} buses listed; match: {idx}")
        if idx is not None or time.time() >= deadline:
            break
        log("No match yet; refreshing in 60s...")
        if not nap(60, cancelled):
            return "cancelled"
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
    shot(page, "03_results")

    card = None
    if idx is None:
        assist(page, log, "03_pick_bus", "no automatic bus match; open the seat map for your bus", cancelled)
    else:
        log("Selected bus: " + " | ".join(l for l in texts[idx].splitlines() if l.strip())[:150])
        card = cards[idx].as_element()
        try:
            btns.nth(idx).click(timeout=5000)
        except Exception:
            assist(page, log, "04_view_seats", "could not click View Seats", cancelled)
    page.wait_for_timeout(2500)
    scope = page  # only one seat map is open at a time; page-level locators are reliable

    # 3. Seats (e.g. U19). Seat labels are exact text like "U19" / "L5".
    wanted = [s.strip().upper() for s in p.get("seats", "").split(",") if s.strip()]
    picked = 0
    unavailable = []
    for s in wanted[: p["passengers"]]:
        if seat_state(page, s) == "booked":
            unavailable.append(s); continue
        seat = scope.get_by_text(re.compile(rf"^\s*{re.escape(s)}\s*$"))
        if seat.count() == 0:
            log(f"Seat {s} not found on the page"); continue
        done = False
        for how in ("normal", "force", "js"):
            try:
                if how == "normal":
                    seat.first.click(timeout=3000)
                elif how == "force":
                    seat.first.click(timeout=3000, force=True)
                else:  # click the seat's container element directly
                    seat.first.evaluate("e => { const c = e.closest('[class*=seat], [class*=Seat], li, td, div[onclick]') || e.parentElement; c.click(); }")
                done = True
                log(f"Clicked seat {s} ({how})")
                break
            except Exception as e:
                log(f"  seat {s} click via {how} failed: {str(e).splitlines()[0][:90]}")
        picked += 1 if done else 0
        page.wait_for_timeout(800)
    if unavailable:
        free = page.locator("div.seat-icon.seat_available span.seat").all_inner_texts()
        shot(page, "05_seat_booked")
        msg = f"SEAT UNAVAILABLE: {', '.join(unavailable)} already booked on this bus."
        log(msg)
        log("Seats still free: " + (", ".join(free) if free else "none"))
        if not loop:
            log("Stopped. Pick another seat and start again.")
        if not NOTIFIED["seat"]:
            notify_mac("VRL Booker", msg)
            NOTIFIED["seat"] = True
        return "seat_booked"
    if not wanted or picked < len(wanted[: p["passengers"]]):
        assist(page, log, "05_seats", f"selected {picked} seat(s); pick the rest", cancelled)
    shot(page, "05_seats_done")
    if not click_btn(scope, r"next", exact=True, log=log):
        assist(page, log, "05_next", "could not click Next", cancelled)
    page.wait_for_timeout(2000)

    # 4. Boarding / dropping points (radio rows; click the row text)
    for label, key in (("boarding", "boarding"), ("dropping", "dropping")):
        want = p.get(key, "").strip()
        ok = choose_point(page, want, log, label) if want else False
        if not ok:
            assist(page, log, f"06_{label}", f"choose the {label} point", cancelled)
    shot(page, "06_points_done"); page.wait_for_timeout(1000)
    log("Clicking CONTINUE...")
    if not click_btn(scope, r"continue", exact=True, log=log):
        assist(page, log, "06_continue", "could not click CONTINUE", cancelled)
    try:
        page.wait_for_url(re.compile("customer_info"), timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(2500)

    # 5. Passenger details page (/customer_info)
    def fill(rx, value):
        if not value:
            return
        for g in (lambda: page.get_by_placeholder(re.compile(rx, re.I)),
                  lambda: page.get_by_label(re.compile(rx, re.I))):
            try:
                g().first.fill(str(value), timeout=2500); return
            except Exception:
                continue
        log(f"  (could not fill field matching '{rx}')")
    fill("first ?name", p.get("first_name")); fill("last ?name", p.get("last_name"))
    fill("^age|age", p.get("age"))
    fill("e-?mail", p.get("email")); fill("mobile|phone", p.get("phone"))
    try:
        page.get_by_text(re.compile(rf"^\s*{p.get('gender', 'Male')}\s*$", re.I)).first.click(timeout=3000)
    except Exception:
        log("  (could not click gender)")
    shot(page, "07_details")
    dismiss_popups(page, log)
    if not click_btn(page, r"proceed", exact=True, log=log):
        assist(page, log, "07_proceed", "fill passenger details / click Proceed", cancelled)
    try:
        page.wait_for_url(re.compile("customer_info_final"), timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(2500)

    # 6. Fare summary -> Pay
    shot(page, "08_final")
    log("Fare page: " + (page.get_by_text(re.compile(r"Total INR [\d.,]+")).first.inner_text() if page.get_by_text(re.compile(r"Total INR")).count() else "total not read"))
    dismiss_popups(page, log, wait_ms=5000)
    if not click_btn(page, r"pay", exact=True, log=log):
        dismiss_popups(page, log, wait_ms=2000)
        if not click_btn(page, r"pay", exact=True, log=log):
            assist(page, log, "08_pay", "click Pay", cancelled)
    try:
        page.wait_for_url(re.compile("juspay"), timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(3000)

    # 7. Juspay: UPI tab is the default -> Generate QR Code
    if not click_btn(page, r"generate qr code", timeout=8000, log=log):
        assist(page, log, "09_qr", "click UPI > Generate QR Code", cancelled)
    page.wait_for_timeout(2000)
    shot(page, "10_qr")
    NOTIFIED["seat"] = False
    log("DONE: scan the QR code in the browser with your UPI app and pay." + (" The seat is now held; this run will retry automatically when the hold expires." if loop else " Stop the run when finished."))
    return "qr"
