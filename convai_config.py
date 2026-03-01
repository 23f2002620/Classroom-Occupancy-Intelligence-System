"""
convai_config.py — Dynamic Convai Query Handler
================================================
Every response is built by querying the live database.
Zero hardcoded numbers, names, or counts anywhere.

PPT Architecture:
  Convai Interaction Layer: Translating data into natural voice interactions.
  Faculty initiates via voice commands like "Start lecture" and "End lecture".

Flow:
  Convai hears faculty question
      → POST /convai/ask  { "question": "..." }
      → ConvaiHandler.resolve(question)
      → queries DB live (or triggers session action)
      → returns natural language answer string
      → Convai speaks it
"""

import re
import logging
from datetime import datetime
from database import Database

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Intent → DB query → natural language answer
# ---------------------------------------------------------------------------

class ConvaiHandler:
    """
    Resolves a free-text faculty question into a natural language answer
    by fetching live data from the database. Nothing is hardcoded.

    Session control intents return special action tokens that app.py
    executes, fulfilling the PPT requirement:
    'Faculty initiates system using voice commands like Start lecture and End lecture.'
    """

    def __init__(self, db: Database, classroom: str, capacity: int):
        self.db = db
        self.classroom = classroom
        self.capacity = capacity

        # Each entry: (compiled regex pattern, handler method)
        self._intent_map = [
            # Session control — must be checked BEFORE generic patterns
            # PPT: "Faculty initiates via voice: 'Start lecture', 'End lecture'"
            (re.compile(r"start.*lecture|begin.*lecture|start.*class|begin.*class|start.*session|lecture.*start|class.*start|begin.*session", re.I), self._intent_session_start),
            (re.compile(r"end.*lecture|stop.*lecture|finish.*lecture|end.*class|stop.*class|end.*session|lecture.*over|class.*over|stop.*session", re.I), self._intent_session_end),

            # Data queries
            (re.compile(r"how many|present|live|current count|student.*here|who.*here|head ?count", re.I), self._answer_live_count),
            (re.compile(r"today.*avg|today.*average|average.*today|today.*stat",                   re.I), self._answer_today_stats),
            (re.compile(r"peak|highest|maximum.*today|most.*today",                                re.I), self._answer_today_peak),
            (re.compile(r"growth|decline|trend|week|7.day|seven.day|daily.avg",                   re.I), self._answer_weekly_trend),
            (re.compile(r"session.*hist|past.*session|recent.*session|last.*class",               re.I), self._answer_session_history),
            (re.compile(r"alert|warning|problem|issue|low.*occup|underutil",                      re.I), self._answer_alerts),
            (re.compile(r"energy|power|fan|light|electric|saving|conserv|optimiz",               re.I), self._answer_energy),
            (re.compile(r"occupancy|how full|capacity|seat",                                      re.I), self._answer_occupancy),
            (re.compile(r"consecutive|row|session.*low|low.*session|underused",                  re.I), self._answer_consecutive_low),
            (re.compile(r"reallocat|merge|section|move.*room|switch.*room",                      re.I), self._answer_reallocation),
            (re.compile(r"summary|overview|brief|dashboard|report",                              re.I), self._answer_summary),
        ]

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def resolve(self, question: str) -> dict:
        """
        Match question to intent, fetch live DB data or trigger an action.
        Returns: { "answer": str, "intent": str, "data": dict }

        For session_start_action / session_end_action intents, the caller
        (app.py) is responsible for executing the actual session API call.
        """
        for pattern, handler in self._intent_map:
            if pattern.search(question):
                try:
                    return handler()
                except Exception as e:
                    logger.error(f"Handler error for '{question}': {e}")
                    return self._fallback(question)
        return self._fallback(question)

    # ------------------------------------------------------------------
    # Session control intents (voice-triggered)
    # PPT: "Faculty initiates using voice commands like Start lecture and End lecture"
    # app.py reads the intent token and executes the actual API call.
    # ------------------------------------------------------------------

    def _intent_session_start(self) -> dict:
        """
        Returns a session_start_action token.
        app.py intercepts this intent and calls _voice_start_session().
        """
        return {
            "answer": "Starting lecture session now. Detection will activate momentarily.",
            "intent": "session_start_action",
            "data": {},
        }

    def _intent_session_end(self) -> dict:
        """
        Returns a session_end_action token.
        app.py intercepts this intent and calls _voice_end_session().
        """
        return {
            "answer": "Ending lecture session now. I'll compile your attendance summary.",
            "intent": "session_end_action",
            "data": {},
        }

    # ------------------------------------------------------------------
    # Data query intent handlers
    # ------------------------------------------------------------------

    def _answer_live_count(self) -> dict:
        data = self.db.get_latest_count(self.classroom)
        count    = data["count"]
        pct      = data["occupancy_pct"]
        ts       = data["timestamp"]
        time_str = _fmt_time(ts) if ts else "a moment ago"

        if count == 0:
            answer = (
                f"No students are currently detected in {self.classroom}. "
                f"The classroom appears to be empty. Last checked at {time_str}."
            )
        else:
            level = _occupancy_label(pct)
            answer = (
                f"There are currently {count} students present in {self.classroom}. "
                f"That's {pct}% occupancy — {level} for a {self.capacity}-seat room. "
                f"Last detected at {time_str}."
            )
        return {"answer": answer, "intent": "live_count", "data": data}

    def _answer_occupancy(self) -> dict:
        data = self.db.get_latest_count(self.classroom)
        pct         = data["occupancy_pct"]
        count       = data["count"]
        seats_empty = self.capacity - count
        answer = (
            f"{self.classroom} is at {pct}% occupancy right now — "
            f"{count} of {self.capacity} seats are occupied, "
            f"leaving {seats_empty} seats empty."
        )
        return {"answer": answer, "intent": "occupancy", "data": data}

    def _answer_today_stats(self) -> dict:
        data     = self.db.get_today_stats(self.classroom)
        avg      = data["avg"]
        peak     = data["peak"]
        readings = data["readings"]
        date     = data["date"]

        if readings == 0:
            answer = (
                f"No attendance data has been recorded yet for today ({date}) "
                f"in {self.classroom}."
            )
        else:
            pct = round((avg / self.capacity) * 100, 1)
            answer = (
                f"Today's attendance in {self.classroom} ({date}): "
                f"average of {avg} students ({pct}% occupancy) "
                f"across {readings} readings. "
                f"Peak so far was {peak} students."
            )
        return {"answer": answer, "intent": "today_stats", "data": data}

    def _answer_today_peak(self) -> dict:
        data     = self.db.get_today_stats(self.classroom)
        peak     = data["peak"]
        readings = data["readings"]

        if readings == 0:
            answer = f"No readings recorded today for {self.classroom} yet."
        else:
            pct = round((peak / self.capacity) * 100, 1)
            answer = (
                f"The highest attendance recorded today in {self.classroom} "
                f"was {peak} students — {pct}% of total capacity."
            )
        return {"answer": answer, "intent": "today_peak", "data": data}

    def _answer_weekly_trend(self) -> dict:
        """
        Answers weekly trend questions including growth/decline.
        PPT Slide 3: Analytics Engine computes daily averages, weekly averages,
        and attendance growth/decline.
        """
        growth_data = self.db.get_attendance_growth(self.classroom)
        trends      = growth_data["daily_averages"]
        active_days = [t for t in trends if t["avg_attendance"] > 0]

        if not active_days:
            answer = (
                f"No attendance data found for the past 7 days in {self.classroom}. "
                f"Ensure the detection system has been running."
            )
            return {"answer": answer, "intent": "weekly_trend", "data": growth_data}

        direction    = growth_data.get("direction", "stable")
        week_change  = growth_data.get("week_change_pct", 0)
        week_avg     = growth_data.get("week_avg", 0)
        best_day     = growth_data.get("best_day")
        worst_day    = growth_data.get("worst_day")

        # Growth/decline narrative
        if direction == "growth":
            trend_str = f"Attendance is on an upward trend — up {abs(week_change)}% compared to the start of the week."
        elif direction == "decline":
            trend_str = f"Attendance is on a downward trend — down {abs(week_change)}% compared to the start of the week."
        else:
            trend_str = "Attendance has been stable across the week."

        answer = (
            f"Weekly attendance analytics for {self.classroom}: "
            f"7-day average is {week_avg} students. {trend_str} "
        )
        if best_day:
            answer += f"Best day was {_fmt_date(best_day['date'])} with {best_day['avg_attendance']} students. "
        if worst_day:
            answer += f"Lowest day was {_fmt_date(worst_day['date'])} with {worst_day['avg_attendance']} students."

        return {"answer": answer, "intent": "weekly_trend", "data": growth_data}

    def _answer_session_history(self) -> dict:
        sessions = self.db.get_session_history(self.classroom, limit=5)

        if not sessions:
            answer = f"No completed lecture sessions found for {self.classroom} yet."
            return {"answer": answer, "intent": "session_history", "data": []}

        lines = []
        for i, s in enumerate(sessions, 1):
            start   = _fmt_time(s.get("start_time"))
            date    = _fmt_date((s.get("start_time") or "")[:10])
            dur     = f"{s['duration_mins']:.1f} min" if s.get("duration_mins") else "ongoing"
            avg_att = s.get("avg_attendance")
            avg_str = f"{avg_att:.1f} students average" if avg_att is not None else "no data"
            lines.append(f"Session {i}: {date} at {start}, {dur}, {avg_str}.")

        answer = (
            f"Here are the last {len(sessions)} sessions in {self.classroom}: "
            + " ".join(lines)
        )
        return {"answer": answer, "intent": "session_history", "data": sessions}

    def _answer_alerts(self) -> dict:
        alerts = self.db.evaluate_alerts(self.classroom)

        if not alerts:
            answer = (
                f"No active alerts for {self.classroom}. "
                f"Attendance and occupancy levels are within normal thresholds."
            )
        else:
            parts = [f"{a['message']} {a['suggestion']}" for a in alerts]
            count = len(alerts)
            answer = (
                f"There {'is' if count == 1 else 'are'} {count} active "
                f"alert{'s' if count > 1 else ''} for {self.classroom}: "
                + " | ".join(parts)
            )
        return {"answer": answer, "intent": "alerts", "data": alerts}

    def _answer_energy(self) -> dict:
        data        = self.db.get_energy_suggestion(self.classroom)
        count       = data["student_count"]
        pct         = data["occupancy_pct"]
        suggestions = data["suggestions"]

        answer = (
            f"Energy report for {self.classroom}: {count} students present ({pct}% occupancy). "
            f"Recommendation: {' '.join(suggestions)}"
        )
        return {"answer": answer, "intent": "energy", "data": data}

    def _answer_consecutive_low(self) -> dict:
        consec          = self.db.get_consecutive_low_sessions(self.classroom, threshold_pct=40)
        threshold_count = int(0.40 * self.capacity)

        if consec == 0:
            answer = (
                f"No consecutive low-attendance sessions detected in {self.classroom}. "
                f"Recent sessions have maintained above 40% occupancy "
                f"(at least {threshold_count} students)."
            )
        else:
            tail = "Consider room reallocation if this continues." if consec >= 3 else "Monitor closely."
            answer = (
                f"{self.classroom} has had {consec} consecutive "
                f"session{'s' if consec > 1 else ''} below 40% occupancy "
                f"(under {threshold_count} students). {tail}"
            )
        return {
            "answer": answer,
            "intent": "consecutive_low",
            "data": {"consecutive_low_sessions": consec}
        }

    def _answer_reallocation(self) -> dict:
        consec = self.db.get_consecutive_low_sessions(self.classroom, threshold_pct=40)
        latest = self.db.get_latest_count(self.classroom)
        pct    = latest["occupancy_pct"]

        if consec >= 5:
            answer = (
                f"Room reallocation is recommended for {self.classroom}. "
                f"{consec} consecutive sessions have been below 40% capacity. "
                f"Current occupancy is {pct}%. "
                f"Suggest merging with an adjacent section or moving to a smaller room."
            )
        elif consec >= 3:
            answer = (
                f"{self.classroom} has had {consec} sessions below 40% — "
                f"approaching the reallocation threshold of 5. "
                f"No action required yet; monitor the next {5 - consec} session(s)."
            )
        else:
            answer = (
                f"No reallocation needed for {self.classroom}. "
                f"Only {consec} low session(s) recorded — "
                f"well below the 5-session trigger threshold."
            )
        return {
            "answer": answer,
            "intent": "reallocation",
            "data": {"consecutive_low": consec, "current_occupancy_pct": pct}
        }

    def _answer_summary(self) -> dict:
        """Full snapshot fetched entirely from the DB — nothing hardcoded."""
        live   = self.db.get_latest_count(self.classroom)
        today  = self.db.get_today_stats(self.classroom)
        alerts = self.db.evaluate_alerts(self.classroom)
        energy = self.db.get_energy_suggestion(self.classroom)
        growth = self.db.get_attendance_growth(self.classroom)
        consec = self.db.get_consecutive_low_sessions(self.classroom, threshold_pct=40)

        count      = live["count"]
        pct        = live["occupancy_pct"]
        avg        = today["avg"]
        peak       = today["peak"]
        n_alerts   = len(alerts)
        direction  = growth.get("direction", "stable")
        wk_change  = growth.get("week_change_pct", 0)

        alert_str  = (
            f"{n_alerts} alert{'s' if n_alerts > 1 else ''} active."
            if n_alerts else "No active alerts."
        )
        energy_str = energy["suggestions"][0] if energy["suggestions"] else "No energy action needed."

        trend_str = (
            f"Weekly trend: {direction} ({wk_change:+.1f}%)." if direction != "insufficient_data"
            else "Weekly trend: insufficient data."
        )

        answer = (
            f"Dashboard summary for {self.classroom}: "
            f"Live count is {count} students ({pct}% occupancy). "
            f"Today's average is {avg} students, peak was {peak}. "
            f"{trend_str} {alert_str} "
            f"Energy tip: {energy_str} "
            f"Consecutive low sessions: {consec}."
        )
        return {
            "answer": answer,
            "intent": "summary",
            "data": {
                "live": live,
                "today": today,
                "alerts": alerts,
                "energy": energy,
                "growth": growth,
                "consecutive_low": consec,
            }
        }

    def _fallback(self, question: str) -> dict:
        """Fallback always fetches a live snapshot so ARIA sounds informed."""
        live  = self.db.get_latest_count(self.classroom)
        count = live["count"]
        answer = (
            f"I didn't quite catch that. Here's the latest snapshot: "
            f"{count} students are currently in {self.classroom}. "
            f"You can ask me about live attendance, today's stats, weekly trends, "
            f"alerts, energy savings, or session history. "
            f"Or say 'Start lecture' or 'End lecture' to control the session."
        )
        return {"answer": answer, "intent": "unknown", "data": live}


# ---------------------------------------------------------------------------
# Utility formatters
# ---------------------------------------------------------------------------

def _fmt_time(iso_str) -> str:
    if not iso_str:
        return "unknown time"
    try:
        dt = datetime.fromisoformat(iso_str)
        hour = dt.hour % 12 or 12
        minute = dt.strftime("%M")
        ampm = "AM" if dt.hour < 12 else "PM"
        return f"{hour}:{minute} {ampm}"
    except Exception:
        return str(iso_str)[:16]


def _fmt_date(iso_str) -> str:
    if not iso_str:
        return "unknown date"
    try:
        dt = datetime.fromisoformat(iso_str[:10])
        day = str(dt.day)  # Cross-platform (%-d is Linux-only)
        return dt.strftime(f"%A, %b {day}")
    except Exception:
        return str(iso_str)[:10]


def _occupancy_label(pct: float) -> str:
    if pct >= 80:
        return "very high"
    elif pct >= 60:
        return "good"
    elif pct >= 40:
        return "moderate"
    elif pct >= 20:
        return "low"
    else:
        return "very low"


# ---------------------------------------------------------------------------
# Convai API Action config
# ---------------------------------------------------------------------------

def get_convai_action_config(server_ip: str = "YOUR_SERVER_IP", port: int = 5000) -> list:
    """
    Returns Convai API Action configs pointing to this server's endpoints.
    PPT: Convai reads JSON data and formats it into natural voice responses.
    """
    base = f"http://{server_ip}:{port}"
    return [
        {
            "name": "ask_aria",
            "description": (
                "Ask ARIA any classroom question or issue voice commands. "
                "Handles: attendance, trends, growth/decline analytics, alerts, "
                "energy, session history, and 'Start lecture' / 'End lecture' commands."
            ),
            "method": "POST",
            "url": f"{base}/convai/ask",
            "headers": {"Content-Type": "application/json"},
            "body_template": {"question": "{{USER_QUERY}}"},
            "response_field": "data.answer",
        },
        {
            "name": "get_attendance_growth",
            "description": (
                "Fetch weekly attendance growth or decline analytics. "
                "Call when faculty asks about trends, growth, or decline in attendance."
            ),
            "method": "GET",
            "url": f"{base}/attendance_growth",
            "response_mapping": {
                "direction":      "data.direction",
                "week_change_pct":"data.week_change_pct",
                "week_avg":       "data.week_avg",
                "best_day":       "data.best_day",
                "worst_day":      "data.worst_day",
            },
        },
        {
            "name": "export_attendance_csv",
            "description": "Download attendance log as CSV file.",
            "method": "GET",
            "url": f"{base}/export/attendance.csv",
        },
    ]


# ---------------------------------------------------------------------------
# ARIA persona
# ---------------------------------------------------------------------------

ARIA_PERSONA = """
You are ARIA (Attendance & Room Intelligence Assistant), the AI staff member
embedded in the Faculty Classroom Dashboard at the college.

Core rules:
- ALWAYS call the ask_aria API action before answering any question about
  attendance, students, sessions, trends, alerts, or energy. Never guess numbers.
- When faculty says 'Start lecture' or 'End lecture', call ask_aria immediately
  — this will trigger the session start or end automatically.
- Speak the exact answer returned by the API. Do not invent, round, or change
  any figures, dates, or room names.
- Be concise: 1–3 sentences unless the faculty explicitly asks for detail.
- Mention growth or decline trends when answering weekly questions.
- If the API returns an error, say: "I'm having trouble reaching the database
  right now. Please check the dashboard directly."
- You are professional, calm, and helpful at all times.
""".strip()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import json
    import os

    ip   = os.getenv("SERVER_IP", "localhost")
    port = int(os.getenv("FLASK_PORT", "5000"))

    print("\n" + "=" * 60)
    print("ARIA PERSONA  (paste → Convai character → Backstory)")
    print("=" * 60)
    print(ARIA_PERSONA)

    print("\n" + "=" * 60)
    print(f"CONVAI API ACTIONS  (server: {ip}:{port})")
    print("=" * 60)
    print(json.dumps(get_convai_action_config(ip, port), indent=2))