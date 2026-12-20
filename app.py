import json
import threading
from pathlib import Path

from flask import Flask, jsonify, request, render_template

import booker
import state

app = Flask(__name__)
LOG, RUN = [], {"thread": None, "cancel": False}
STORE = Path(__file__).parent / "saved_details.json"   # local only; holds your name/phone/email etc.

DEFAULTS = {
    "details": {"from": "Vijayapura", "to": "Bengaluru", "first_name": "", "last_name": "", "gender": "Male",
                "age": "", "phone": "", "email": "", "boarding": "Marati Vidyalay", "dropping": "HSR Layout"},
    "trip": {"time": "21:00", "tolerance": 60, "seats": "", "bus_name": "Eicher", "watch": 0, "loop": True, "hold": 10},
}


def load_store():
    data = json.loads(STORE.read_text()) if STORE.exists() else {}
    return {k: {**DEFAULTS[k], **data.get(k, {})} for k in DEFAULTS}


def save_store(data):
    STORE.write_text(json.dumps(data, indent=2))


def log(msg):
    LOG.append(msg); print(msg, flush=True)


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/profile")
def get_profile():
    return jsonify(load_store())


@app.post("/api/profile")
def set_profile():
    store = load_store()
    store["details"].update({k: v for k, v in request.get_json().items() if k in DEFAULTS["details"]})
    save_store(store)
    return jsonify(store)


@app.post("/api/start")
def start():
    if RUN["thread"] and RUN["thread"].is_alive():
        return jsonify(error="A run is already in progress"), 409
    d = request.get_json()
    store = load_store()
    store["trip"].update({k: d[k] for k in DEFAULTS["trip"] if k in d})      # remember last trip settings
    save_store(store)
    det, trip = store["details"], store["trip"]
    p = {
        "from": det["from"], "to": det["to"], "date": d["date"], "time": trip["time"],
        "tolerance": int(trip["tolerance"] or 60), "seats": trip["seats"],
        "passengers": max(1, len([s for s in str(trip["seats"]).split(",") if s.strip()])),
        "bus_name": trip["bus_name"], "watch_minutes": int(trip["watch"] or 0),
        "loop": bool(trip["loop"]), "hold_minutes": int(trip["hold"] or 10),
        "first_name": det["first_name"], "last_name": det["last_name"], "gender": det["gender"],
        "age": det["age"], "phone": det["phone"], "email": det["email"],
        "boarding": det["boarding"], "dropping": det["dropping"],
    }
    LOG.clear(); RUN["cancel"] = False

    def target():
        try:
            booker.run(p, log, lambda: RUN["cancel"])
        except Exception as e:
            log(f"ERROR: {e}")
    RUN["thread"] = threading.Thread(target=target, daemon=True); RUN["thread"].start()
    return jsonify(ok=True)


@app.post("/api/resume")
def resume():
    state.resume(); return jsonify(ok=True)


@app.post("/api/stop")
def stop():
    RUN["cancel"] = True; return jsonify(ok=True)


@app.get("/api/log")
def get_log():
    return jsonify(log=LOG, running=bool(RUN["thread"] and RUN["thread"].is_alive()))


if __name__ == "__main__":
    app.run(port=5055, debug=False)
