# VRL Booker
Local web app that opens a visible Chromium window, searches vrlbus.in for your route/date/time,
picks the closest bus, selects seats, fills passenger details, and **stops at the UPI QR code (you scan and pay)**.

## Run (on your Mac)
    cd vrl-booker
    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt && playwright install chromium
    python app.py        # open http://localhost:5055

## Important
- The VRL site's markup was not inspectable when this was written (JS-rendered). Steps that fail fall back to
  **manual assist**: the browser waits, you do the step by hand, then click *Resume* in the UI.
- Look in `debug/` (screenshots + HTML) after a run, then edit `SELECTORS` in `booker.py` so the step is automatic next time.
- Login/OTP is done by you in the window; the session persists in `profile/`.
- `python test_picker.py` checks the time-matching logic.
