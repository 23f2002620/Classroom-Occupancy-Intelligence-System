"""
app.py - Flask API Server
All endpoints return JSON. Consumed by Convai and the Faculty Dashboard.
"""

import logging
import os
from datetime import datetime
from typing import Optional
from flask import Flask, jsonify, request, render_template, Response, send_from_directory
from flask_cors import CORS

from database import Database
from detection import PersonDetector
from convai_config import ConvaiHandler, ARIA_PERSONA
from convai_client import init_convai
from aria_voice import AriaVoice

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)  # Allow Convai to call from any origin

# ── Content-Security-Policy ──────────────────────────────────────────────
# FIX: Add CSP headers that allow Convai widget assets (scripts, wasm, media,
# WebSocket connections) to load from convai.com and unpkg.com.
# Without this, the browser may block Convai's CDN resources.
@app.after_request
def add_csp_headers(response):
    csp = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' "
            "https://unpkg.com https://*.convai.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: blob: https://*.convai.com; "
        "media-src 'self' blob: https://*.convai.com; "
        "connect-src 'self' https://*.convai.com wss://*.convai.com; "
        "worker-src 'self' blob:; "
        "child-src 'self' blob:; "
        "object-src 'none';"
    )
    response.headers['Content-Security-Policy'] = csp
    return response

# Global state
CLASSROOM_ID = os.getenv("CLASSROOM_ID", "ROOM-101")
CLASSROOM_CAPACITY = int(os.getenv("CLASSROOM_CAPACITY", "60"))
CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "0"))

db = Database(capacity=CLASSROOM_CAPACITY)
convai = ConvaiHandler(db=db, classroom=CLASSROOM_ID, capacity=CLASSROOM_CAPACITY)

# Boot Convai API integration
convai_client = init_convai(ARIA_PERSONA)

# Convai REST API voice client (Option B)
aria_voice = AriaVoice()

detector = PersonDetector(
    model_path=os.getenv("YOLO_MODEL", "yolov8n.pt"),
    interval=float(os.getenv("LOG_INTERVAL", "10")),
)

# Track active lecture session — Optional[int] for Python 3.9 compatibility
active_session_id: Optional[int] = None


# ---------------------------------------------------------------------------
# Wire up detector → DB
# ---------------------------------------------------------------------------

def on_detection(count: int, timestamp: datetime):
    db.log_attendance(count, timestamp, classroom=CLASSROOM_ID)
    logger.info(f"[{timestamp.strftime('%H:%M:%S')}] Logged {count} students in {CLASSROOM_ID}")


detector.add_callback(on_detection)
# Detector does NOT auto-start — it starts only when a lecture session begins.


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def success(data: dict, status: int = 200):
    return jsonify({"status": "ok", "data": data}), status


def error(message: str, status: int = 400):
    return jsonify({"status": "error", "message": message}), status


# ---------------------------------------------------------------------------
# Pages — Option A: Serve React build in production
# ---------------------------------------------------------------------------
# In dev:  run Flask on :5000, Vite on :3000 (Vite proxies API calls to Flask)
# In prod: `cd frontend && npm run build` → builds to static/react/
#          Flask then serves index.html for all non-API routes (SPA mode)

import os as _os

REACT_BUILD = _os.path.join(_os.path.dirname(__file__), "static", "react")

@app.get("/")
def index():
    react_index = _os.path.join(REACT_BUILD, "index.html")
    if _os.path.exists(react_index):
        # Production: serve the built React app
        return app.send_static_file("react/index.html")
    # Fallback: serve legacy dashboard.html (if React not built yet)
    return render_template("dashboard.html")

@app.route("/app", defaults={"path": ""})
@app.route("/app/<path:path>")
def react_app(path):
    """Catch-all for React Router — serves index.html for any /app/* path."""
    react_index = _os.path.join(REACT_BUILD, "index.html")
    if _os.path.exists(react_index):
        return app.send_static_file("react/index.html")
    return render_template("dashboard.html")


# ---------------------------------------------------------------------------
# Core Data Endpoints
# ---------------------------------------------------------------------------

@app.get("/live_attendance")
def live_attendance():
    """
    Returns real-time student count.
    PPT: Vision Layer — live student counting using object detection.
    Convai calls: "How many students are present right now?"
    """
    data = db.get_latest_count(CLASSROOM_ID)
    data["classroom"] = CLASSROOM_ID
    data["capacity"] = CLASSROOM_CAPACITY
    data["live_count"] = detector.latest_count  # Most recent frame count (pre-log)
    return success(data)


@app.get("/session_stats")
def session_stats():
    """
    Returns current session info and today's aggregate stats.
    PPT: Analytics Engine — session durations, average attendance.
    Convai calls: "How was today's lecture session?"
    """
    today = db.get_today_stats(CLASSROOM_ID)
    sessions = db.get_session_history(CLASSROOM_ID, limit=5)
    return success({
        "classroom": CLASSROOM_ID,
        "today": today,
        "recent_sessions": sessions,
        "active_session_id": active_session_id,
    })


@app.get("/weekly_trends")
def weekly_trends():
    """
    Returns last 7 days average attendance with growth/decline % change.
    PPT: Analytics Engine — daily averages, weekly averages, attendance growth/decline.
    Convai calls: "Show the weekly attendance trend."
    """
    trends = db.get_weekly_trend(CLASSROOM_ID)
    return success({
        "classroom": CLASSROOM_ID,
        "capacity": CLASSROOM_CAPACITY,
        "trends": trends,
    })


@app.get("/attendance_growth")
def attendance_growth():
    """
    Returns attendance growth/decline analytics summary.
    PPT Slide 3: 'Computes daily averages, weekly averages, and attendance growth/decline.'
    This endpoint surfaces that data explicitly for the dashboard and Convai.
    """
    growth = db.get_attendance_growth(CLASSROOM_ID)
    return success({
        "classroom": CLASSROOM_ID,
        "capacity": CLASSROOM_CAPACITY,
        **growth,
    })


@app.get("/alerts")
def alerts():
    """
    Returns active threshold-based alerts.
    PPT: Actionable Alerts — room reallocation and energy optimization.
    Convai calls: "Are there any alerts I should know about?"
    """
    active_alerts = db.evaluate_alerts(CLASSROOM_ID)
    return success({
        "classroom": CLASSROOM_ID,
        "alert_count": len(active_alerts),
        "alerts": active_alerts,
    })


@app.get("/energy_suggestion")
def energy_suggestion():
    """
    Returns energy optimization suggestions based on current count.
    PPT: Actionable Alerts — energy optimization based on simple threshold logic.
    Convai calls: "What are the energy recommendations?"
    """
    suggestion = db.get_energy_suggestion(CLASSROOM_ID)
    suggestion["classroom"] = CLASSROOM_ID
    return success(suggestion)


# ---------------------------------------------------------------------------
# CSV Export Endpoints
# PPT spec: "Database: SQLite / CSV — lightweight storage"
# ---------------------------------------------------------------------------

@app.get("/export/attendance.csv")
def export_attendance_csv():
    """
    Download attendance log as CSV for the last 7 days (default) or ?days=N.
    PPT spec: SQLite / CSV — lightweight storage for timestamps and numeric counts.
    """
    days = request.args.get("days", default=7, type=int)
    csv_text = db.export_attendance_csv(CLASSROOM_ID, days=days)
    filename = f"attendance_{CLASSROOM_ID}_{datetime.now().strftime('%Y%m%d')}.csv"
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.get("/export/sessions.csv")
def export_sessions_csv():
    """
    Download all session records as CSV.
    PPT spec: CSV export for lightweight session record keeping.
    """
    csv_text = db.export_sessions_csv(CLASSROOM_ID)
    filename = f"sessions_{CLASSROOM_ID}_{datetime.now().strftime('%Y%m%d')}.csv"
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---------------------------------------------------------------------------
# Session Control
# PPT: "Faculty initiates the system using voice commands like 'Start lecture'
#       and 'End lecture'." — triggered both from dashboard buttons AND from
#       Convai voice intent (via /convai/ask → session_action resolver).
# ---------------------------------------------------------------------------

@app.post("/session/start")
def session_start():
    global active_session_id
    if active_session_id is not None:
        return error("A session is already active. End it before starting a new one.", 409)
    faculty = request.json.get("faculty", "Faculty") if request.is_json else "Faculty"
    active_session_id = db.start_session(CLASSROOM_ID, faculty)

    # Start YOLO detection only now (PPT: Vision Layer activates on lecture start)
    detector.start(camera_index=CAMERA_INDEX)
    logger.info("Detector STARTED — lecture session begun.")

    return success({
        "session_id": active_session_id,
        "started_at": datetime.now().isoformat(),
        "message": "Lecture session started. Detection is now active.",
    })


@app.post("/session/end")
def session_end():
    global active_session_id
    if active_session_id is None:
        return error("No active session to end.", 404)

    # Stop YOLO detection first
    detector.stop()
    logger.info("Detector STOPPED — lecture session ended.")

    result = db.end_session(active_session_id, CLASSROOM_ID)
    result["session_id"] = active_session_id
    result["ended_at"] = datetime.now().isoformat()
    active_session_id = None
    return success(result)


@app.get("/session/status")
def session_status():
    return success({
        "active": active_session_id is not None,
        "session_id": active_session_id,
    })


# ---------------------------------------------------------------------------
# ARIA Voice — Convai REST API
# ---------------------------------------------------------------------------

@app.post("/aria/chat")
def aria_chat():
    """
    Main ARIA endpoint. Flow:
      1. Receive faculty question (text or voice-transcribed)
      2. Resolve intent — including session start/end voice commands
      3. Fetch live DB context via ConvaiHandler
      4. POST to Convai REST API → get text + base64 WAV back
      5. Return both to browser — JS displays text and plays audio

    PPT: Convai Interaction Layer — translating data into natural voice interactions.
    PPT: 'Faculty initiates via voice commands like Start lecture and End lecture.'

    Request:  { "question": "Start lecture", "session_id": "-1" }
    Response: { "text": "...", "audio_b64": "...", "session_id": "...", "ok": true }
    """
    body       = request.get_json(silent=True) or {}
    question   = body.get("question", "").strip()
    session_id = body.get("session_id", "-1")

    if not question:
        return error("Field 'question' is required.", 400)

    # Step 1: resolve intent — may include session control actions
    db_result  = convai.resolve(question)
    db_answer  = db_result.get("answer", "")
    intent     = db_result.get("intent", "unknown")

    # Step 2: Execute session actions triggered by voice commands
    # PPT: "Faculty initiates via voice commands like 'Start lecture' and 'End lecture'"
    if intent == "session_start_action":
        action_result = _voice_start_session()
        db_answer = action_result["message"]
    elif intent == "session_end_action":
        action_result = _voice_end_session()
        db_answer = action_result["message"]

    # Step 3: Build enriched prompt for Convai
    enriched = (
        f"[LIVE CLASSROOM DATA: {db_answer}] "
        f"The faculty said: {question}. "
        f"Respond naturally as ARIA, the classroom AI assistant, "
        f"using the live data above. Be concise and helpful."
    )

    # Step 4: Call Convai REST API
    voice_result = aria_voice.speak(enriched, session_id)

    # Step 5: Fall back to DB answer if Convai unavailable
    if not voice_result["ok"] or not voice_result["text"]:
        voice_result["text"] = db_answer

    return success({
        "text"      : voice_result["text"],
        "audio_b64" : voice_result["audio_b64"],
        "session_id": voice_result["session_id"],
        "ok"        : voice_result["ok"],
        "db_answer" : db_answer,
        "intent"    : intent,
    })


def _voice_start_session() -> dict:
    """
    Executes session start triggered by voice command.
    PPT: 'Faculty initiates system using voice commands like Start lecture.'
    """
    global active_session_id
    if active_session_id is not None:
        return {"message": "A lecture session is already active.", "started": False}
    active_session_id = db.start_session(CLASSROOM_ID, "Faculty (voice)")
    detector.start(camera_index=CAMERA_INDEX)
    logger.info("Detector STARTED via voice command.")
    return {
        "message": (
            f"Lecture session started via voice command. "
            f"Detection is now active for {CLASSROOM_ID}. "
            f"Session ID: {active_session_id}."
        ),
        "started": True,
        "session_id": active_session_id,
    }


def _voice_end_session() -> dict:
    """
    Executes session end triggered by voice command.
    PPT: 'Faculty ends lecture via voice command like End lecture.'
    """
    global active_session_id
    if active_session_id is None:
        return {"message": "No active lecture session to end.", "ended": False}
    detector.stop()
    result = db.end_session(active_session_id, CLASSROOM_ID)
    sid = active_session_id
    active_session_id = None
    logger.info("Detector STOPPED via voice command.")
    return {
        "message": (
            f"Lecture session ended via voice command. "
            f"Duration: {result['duration_mins']} minutes. "
            f"Average attendance: {result['avg_attendance']} students."
        ),
        "ended": True,
        "session_id": sid,
        **result,
    }


# ---------------------------------------------------------------------------
# Convai Dynamic Ask Endpoint
# ---------------------------------------------------------------------------

@app.post("/convai/ask")
def convai_ask():
    """
    Main Convai endpoint. Resolves intent, queries DB live, returns answer.
    Also handles voice-triggered session control (Start/End lecture).
    PPT: Convai Interaction Layer + Voice-commanded session management.

    Request:  { "question": "Start lecture" }
    Response: { "status": "ok", "data": { "answer": "...", "intent": "...", "data": {...} } }
    """
    body     = request.get_json(silent=True) or {}
    question = body.get("question", "").strip()

    if not question:
        return error("Field 'question' is required.", 400)

    result = convai.resolve(question)
    intent = result.get("intent", "unknown")

    # Execute session actions triggered via Convai voice intent
    if intent == "session_start_action":
        action = _voice_start_session()
        result["answer"] = action["message"]
        result["data"]   = action
    elif intent == "session_end_action":
        action = _voice_end_session()
        result["answer"] = action["message"]
        result["data"]   = action

    return success(result)


@app.get("/convai/status")
def convai_status():
    """Returns whether Convai integration is active and which character is connected."""
    if convai_client:
        char = convai_client.get_character() or {}
        return success({
            "active":         True,
            "character_id":   convai_client.cfg.character_id,
            "character_name": char.get("character_name", "ARIA"),
            "server_url":     convai_client.cfg.server_url,
        })
    return success({
        "active":  False,
        "reason":  "CONVAI_API_KEY or CONVAI_CHARACTER_ID not set in environment.",
        "fallback": "Using built-in ARIA chat panel (POST /convai/ask).",
    })


@app.post("/convai/query")
def convai_query_legacy():
    """
    Legacy action-based endpoint (kept for backward compatibility).
    Prefer /convai/ask for all new Convai integrations.
    """
    body   = request.get_json(silent=True) or {}
    action = body.get("action", "").lower().strip()

    ACTION_MAP = {
        "live_count":      lambda: db.get_latest_count(CLASSROOM_ID),
        "today_stats":     lambda: db.get_today_stats(CLASSROOM_ID),
        "weekly_trends":   lambda: db.get_weekly_trend(CLASSROOM_ID),
        "alerts":          lambda: db.evaluate_alerts(CLASSROOM_ID),
        "energy":          lambda: db.get_energy_suggestion(CLASSROOM_ID),
        "session_history": lambda: db.get_session_history(CLASSROOM_ID, limit=5),
        "attendance_growth": lambda: db.get_attendance_growth(CLASSROOM_ID),
    }

    if action not in ACTION_MAP:
        return error(
            f"Unknown action '{action}'. Valid: {', '.join(ACTION_MAP.keys())}. "
            f"Or use POST /convai/ask with a natural language question.",
            400,
        )

    result = ACTION_MAP[action]()
    return success({"action": action, "result": result})


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    return jsonify({
        "status": "healthy",
        "classroom": CLASSROOM_ID,
        "detector_active": active_session_id is not None,
        "detector_running": detector._thread is not None and detector._thread.is_alive(),
        "active_session": active_session_id,
        "timestamp": datetime.now().isoformat(),
    })


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)