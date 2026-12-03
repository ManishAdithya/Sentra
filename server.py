"""Web console for the periocular authentication system.

Run:  python server.py      then open  http://localhost:8000
The browser captures the webcam and streams frames over a WebSocket; all biometric
processing (landmarks, liveness, features, BioHash, matching) happens here, locally.
"""
import argparse
import asyncio
import json
import os
import webbrowser

import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from periocular.session import Session
from periocular.system import PeriocularAuth

ROOT = os.path.dirname(os.path.abspath(__file__))
app = FastAPI(title="Periocular ID")
AUTH = None


def auth():
    global AUTH
    if AUTH is None:
        print("Loading models ...")
        AUTH = PeriocularAuth()
    return AUTH


@app.get("/")
def index():
    return FileResponse(os.path.join(ROOT, "web", "index.html"))


@app.get("/api/state")
def state():
    a = auth()
    users = [{"name": u, "version": r.get("version", 1), "enrolled": r.get("enrolled", ""), "bits": r.get("bits")}
             for u, r in sorted(a.store.db.items(), key=lambda kv: kv[1].get("enrolled", ""), reverse=True)]
    cfg = a.emb.cfg
    return {"users": users, "threshold": a.threshold, "bits": cfg.get("biohash_bits", 1024),
            "features": cfg.get("features"), "trained_on": cfg.get("trained_on")}


@app.get("/api/template/{user}")
def template(user: str):
    rec = auth().store.db.get(user)
    if rec is None:
        return JSONResponse({"error": "unknown user"}, 404)
    return {"user": user, **{k: rec[k] for k in ("salt", "template", "bits", "version", "enrolled") if k in rec}}


@app.get("/api/audit")
def audit(n: int = 60):
    p = os.path.join(os.path.dirname(auth().store.path), "audit_log.jsonl")
    if not os.path.exists(p):
        return []
    lines = open(p).read().splitlines()[-n:]
    return [json.loads(l) for l in reversed(lines) if l.strip()]


@app.get("/api/metrics")
def metrics():
    out = {}
    p = os.path.join(ROOT, "results", "results.json")
    if os.path.exists(p):
        r = json.load(open(p))
        out["table"] = r["table"]
        out["biohash"] = r["biohash"]
    p = os.path.join(ROOT, "results", "liveness_attack.json")
    if os.path.exists(p):
        out["liveness"] = json.load(open(p))
    return out


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    a = auth()
    sess = await asyncio.to_thread(Session, a)
    task = None
    try:
        while True:
            msg = await sock.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("text"):
                cmd = json.loads(msg["text"])
                if cmd.get("cmd") in ("enrol", "verify", "revoke"):
                    err = sess.start(cmd["cmd"], cmd.get("user"), cmd.get("pin"))
                    await sock.send_json({"type": "ack", "cmd": cmd["cmd"], "error": err})
                elif cmd.get("cmd") == "cancel":
                    sess.cancel()
                    await sock.send_json({"type": "ack", "cmd": "cancel", "error": None})
                continue
            data = msg.get("bytes")
            if not data:
                continue
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            out = await asyncio.to_thread(sess.process, img)
            if sess.phase == "compute" and task is None:
                sess.phase = "computing"
                task = asyncio.create_task(asyncio.to_thread(sess.compute))
            if sess.phase == "done" and sess.result is not None:
                out["result"] = sess.result
                sess.reset()
                task = None
            out["type"] = "frame"
            out["phase"] = sess.phase if "result" not in out else "done"
            await sock.send_json(out)
    except WebSocketDisconnect:
        pass
    finally:
        sess.close()


app.mount("/results", StaticFiles(directory=os.path.join(ROOT, "results")), name="results")
app.mount("/static", StaticFiles(directory=os.path.join(ROOT, "web")), name="static")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    auth()
    url = f"http://localhost:{a.port}"
    print(f"\n  Periocular ID console running at {url}\n  (Ctrl+C to stop)\n")
    if not a.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")
