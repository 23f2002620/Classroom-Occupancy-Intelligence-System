# 🎓 AI Conversational Classroom Intelligence System

> Real-time YOLO person detection · Flask API · Convai AI Staff · Privacy-first

---

## Architecture

```
[ Webcam / CCTV ]
        ↓
[ YOLO Person Detection ]  ← detection.py
        ↓
[ Live Student Count ]
        ↓
[ SQLite Database ]        ← database.py
        ↓
[ Analytics Engine ]       ← database.py (threshold logic, no ML)
        ↓
[ Flask API Server ]       ← app.py  :5000
        ↓
[ Convai Virtual Staff ]   ← convai_config.py
        ↓
[ Faculty Dashboard ]      ← templates/dashboard.html
```

---

## Quick Start

### 1. Clone / extract the project
```bash
cd classroom_ai
```

### 2. Create virtual environment
```bash
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```
> YOLOv8 (`yolov8n.pt`) downloads automatically on first run (~6MB).

### 4. Configure environment
```bash
cp .env.example .env
# Edit .env — set CLASSROOM_CAPACITY, CAMERA_INDEX, etc.
```

### 5. Run
```bash
python app.py
```

Open **http://localhost:5000** — the Faculty Dashboard loads immediately.

---

## API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/live_attendance` | GET | Real-time student count + occupancy % |
| `/session_stats` | GET | Today's avg/peak + recent sessions |
| `/weekly_trends` | GET | 7-day attendance with % change |
| `/alerts` | GET | Active threshold alerts |
| `/energy_suggestion` | GET | Energy optimization tips |
| `/session/start` | POST | Begin lecture session |
| `/session/end` | POST | End session + get summary |
| `/session/status` | GET | Is a session active? |
| `/convai/query` | POST | NLP action bridge for Convai |
| `/health` | GET | System health check |

### Example responses

**GET /live_attendance**
```json
{
  "status": "ok",
  "data": {
    "count": 34,
    "live_count": 36,
    "timestamp": "2025-03-15T10:42:00",
    "occupancy_pct": 56.7,
    "classroom": "ROOM-101",
    "capacity": 60
  }
}
```

**GET /alerts**
```json
{
  "status": "ok",
  "data": {
    "alert_count": 1,
    "alerts": [
      {
        "type": "ENERGY_OPTIMIZATION",
        "severity": "INFO",
        "message": "Only 12 students present.",
        "suggestion": "Recommend switching off two fan rows to conserve energy."
      }
    ]
  }
}
```

**POST /convai/query**
```json
// Request
{ "action": "live_count" }

// Response
{
  "status": "ok",
  "data": {
    "action": "live_count",
    "result": { "count": 34, "occupancy_pct": 56.7 }
  }
}
```

Available actions: `live_count`, `today_stats`, `weekly_trends`, `alerts`, `energy`, `session_history`

---

## Alert Thresholds (no ML — pure math)

| Alert | Condition | Action |
|---|---|---|
| Low Occupancy | Occupancy < 30% | Warning message |
| Energy Optimization | Students < 15 | Fan/light suggestions |
| Room Reallocation | < 40% for 5+ sessions | Suggest merge |

Change thresholds in `database.py → evaluate_alerts()`.

---

## Convai Integration

See `convai_config.py` for full setup. Summary:

1. Create a Convai character at https://convai.com
2. Add API Actions pointing to `http://YOUR_IP:5000/...`
3. Embed the Convai widget in `templates/dashboard.html`
4. Convai reads JSON → formats natural language response → speaks to faculty

---

## Privacy & Ethics

- ✅ Only integer counts stored — no video, no faces, no names
- ✅ Frames processed in RAM only, never written to disk
- ✅ No biometric data of any kind
- ✅ GDPR-compatible data model
- ✅ Detection stops immediately on `detector.stop()`

---

## Simulation Mode

If no camera is available, the system auto-detects this and runs a random count
simulator (10–45 students). Perfect for demos without hardware.

---

## Project Structure

```
classroom_ai/
├── app.py              # Flask server + API endpoints
├── detection.py        # YOLO person detector (threaded)
├── database.py         # SQLite + analytics engine
├── convai_config.py    # Convai setup guide + action configs
├── requirements.txt    # Python dependencies
├── .env.example        # Environment variables template
├── templates/
│   └── dashboard.html  # Faculty dashboard (HTML/JS/CSS)
└── classroom.db        # Auto-created SQLite database
```
