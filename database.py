"""
database.py - SQLite Data & Analytics Layer
Stores only numeric counts + timestamps. No biometrics. No video.
Supports CSV export as per project spec (SQLite / CSV).
"""

import csv
import io
import sqlite3
import threading
from datetime import datetime, timedelta
from contextlib import contextmanager
from typing import Optional
import logging

logger = logging.getLogger(__name__)

DB_PATH = "classroom.db"
CLASSROOM_CAPACITY = 60  # Default capacity; override per deployment


class Database:
    """Thread-safe SQLite wrapper with analytics queries and CSV export."""

    def __init__(self, db_path: str = DB_PATH, capacity: int = CLASSROOM_CAPACITY):
        self.db_path = db_path
        self.capacity = capacity
        self._lock = threading.Lock()
        self._init_schema()

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _init_schema(self):
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS attendance_log (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp   TEXT NOT NULL,
                    classroom   TEXT NOT NULL DEFAULT 'ROOM-101',
                    count       INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    classroom       TEXT NOT NULL DEFAULT 'ROOM-101',
                    start_time      TEXT NOT NULL,
                    end_time        TEXT,
                    duration_mins   REAL,
                    avg_attendance  REAL,
                    faculty         TEXT DEFAULT 'Faculty'
                );

                CREATE INDEX IF NOT EXISTS idx_attendance_ts
                    ON attendance_log(timestamp);

                CREATE INDEX IF NOT EXISTS idx_sessions_start
                    ON sessions(start_time);
            """)
        logger.info("Database schema ready.")

    @contextmanager
    def _conn(self):
        with self._lock:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Write Operations
    # ------------------------------------------------------------------

    def log_attendance(self, count: int, timestamp: datetime, classroom: str = "ROOM-101"):
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO attendance_log (timestamp, classroom, count) VALUES (?, ?, ?)",
                (timestamp.isoformat(), classroom, count),
            )

    def start_session(self, classroom: str = "ROOM-101", faculty: str = "Faculty") -> int:
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO sessions (classroom, start_time, faculty) VALUES (?, ?, ?)",
                (classroom, datetime.now().isoformat(), faculty),
            )
            return cur.lastrowid

    def end_session(self, session_id: int, classroom: str = "ROOM-101"):
        end_time = datetime.now()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT start_time FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if not row:
                raise ValueError(f"Session {session_id} not found.")

            start_time = datetime.fromisoformat(row["start_time"])
            duration = (end_time - start_time).total_seconds() / 60

            avg = conn.execute(
                """SELECT AVG(count) as avg FROM attendance_log
                   WHERE classroom = ? AND timestamp BETWEEN ? AND ?""",
                (classroom, row["start_time"], end_time.isoformat()),
            ).fetchone()["avg"] or 0

            conn.execute(
                """UPDATE sessions
                   SET end_time=?, duration_mins=?, avg_attendance=?
                   WHERE id=?""",
                (end_time.isoformat(), round(duration, 2), round(avg, 1), session_id),
            )
        return {"duration_mins": round(duration, 2), "avg_attendance": round(avg, 1)}

    # ------------------------------------------------------------------
    # Read / Analytics
    # ------------------------------------------------------------------

    def get_latest_count(self, classroom: str = "ROOM-101") -> dict:
        with self._conn() as conn:
            row = conn.execute(
                """SELECT count, timestamp FROM attendance_log
                   WHERE classroom = ? ORDER BY timestamp DESC LIMIT 1""",
                (classroom,),
            ).fetchone()
        if not row:
            return {"count": 0, "timestamp": None, "occupancy_pct": 0}
        pct = round((row["count"] / self.capacity) * 100, 1)
        return {"count": row["count"], "timestamp": row["timestamp"], "occupancy_pct": pct}

    def get_today_stats(self, classroom: str = "ROOM-101") -> dict:
        today = datetime.now().date().isoformat()
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT count FROM attendance_log
                   WHERE classroom = ? AND timestamp LIKE ?""",
                (classroom, f"{today}%"),
            ).fetchall()
        counts = [r["count"] for r in rows]
        if not counts:
            return {"avg": 0, "peak": 0, "readings": 0, "date": today}
        return {
            "avg": round(sum(counts) / len(counts), 1),
            "peak": max(counts),
            "readings": len(counts),
            "date": today,
        }

    def get_weekly_trend(self, classroom: str = "ROOM-101") -> list:
        """
        Returns last 7 days of daily average attendance.
        Includes growth/decline % change per day (Analytics Engine — PPT slide 3).
        """
        results = []
        for i in range(6, -1, -1):
            day = (datetime.now() - timedelta(days=i)).date()
            iso = day.isoformat()
            with self._conn() as conn:
                row = conn.execute(
                    """SELECT AVG(count) as avg FROM attendance_log
                       WHERE classroom = ? AND timestamp LIKE ?""",
                    (classroom, f"{iso}%"),
                ).fetchone()
            avg = round(row["avg"] or 0, 1)
            results.append({"date": iso, "avg_attendance": avg})

        # Compute day-over-day % change — growth/decline Analytics Engine
        for i in range(1, len(results)):
            prev = results[i - 1]["avg_attendance"]
            curr = results[i]["avg_attendance"]
            if prev > 0:
                change = round(((curr - prev) / prev) * 100, 1)
                trend  = "growth" if change > 0 else ("decline" if change < 0 else "stable")
            else:
                change = 0
                trend  = "stable"
            results[i]["change_pct"] = change
            results[i]["trend"]      = trend
        if results:
            results[0]["change_pct"] = 0
            results[0]["trend"]      = "stable"

        return results

    def get_attendance_growth(self, classroom: str = "ROOM-101") -> dict:
        """
        Returns a growth/decline summary for the Analytics Engine.
        PPT Slide 3: 'Computes daily averages, weekly averages, and attendance growth/decline.'
        """
        trends = self.get_weekly_trend(classroom)
        active = [t for t in trends if t["avg_attendance"] > 0]

        if len(active) < 2:
            return {
                "direction": "insufficient_data",
                "week_change_pct": 0,
                "week_avg": 0,
                "best_day": None,
                "worst_day": None,
                "daily_averages": trends,
            }

        week_avg    = round(sum(t["avg_attendance"] for t in active) / len(active), 1)
        first_half  = active[:len(active) // 2]
        second_half = active[len(active) // 2:]
        first_avg   = sum(t["avg_attendance"] for t in first_half) / max(len(first_half), 1)
        second_avg  = sum(t["avg_attendance"] for t in second_half) / max(len(second_half), 1)

        week_change = round(((second_avg - first_avg) / first_avg) * 100, 1) if first_avg > 0 else 0
        direction   = "growth" if week_change > 0 else ("decline" if week_change < 0 else "stable")

        best_day  = max(active, key=lambda x: x["avg_attendance"])
        worst_day = min(active, key=lambda x: x["avg_attendance"])

        return {
            "direction": direction,
            "week_change_pct": week_change,
            "week_avg": week_avg,
            "best_day": best_day,
            "worst_day": worst_day,
            "daily_averages": trends,
        }

    def get_session_history(self, classroom: str = "ROOM-101", limit: int = 10) -> list:
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT * FROM sessions WHERE classroom = ?
                   ORDER BY start_time DESC LIMIT ?""",
                (classroom, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_consecutive_low_sessions(
        self, classroom: str = "ROOM-101", threshold_pct: float = 40.0
    ) -> int:
        """Return count of consecutive recent sessions below threshold % capacity."""
        threshold = (threshold_pct / 100) * self.capacity
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT avg_attendance FROM sessions
                   WHERE classroom = ? AND avg_attendance IS NOT NULL
                   ORDER BY start_time DESC LIMIT 10""",
                (classroom,),
            ).fetchall()
        count = 0
        for row in rows:
            if row["avg_attendance"] < threshold:
                count += 1
            else:
                break
        return count

    # ------------------------------------------------------------------
    # Alert Logic (pure threshold, no ML)
    # ------------------------------------------------------------------

    def evaluate_alerts(self, classroom: str = "ROOM-101") -> list:
        alerts = []
        latest = self.get_latest_count(classroom)
        count = latest["count"]
        pct = latest["occupancy_pct"]

        # Low occupancy alert
        if pct < 30:
            alerts.append({
                "type": "LOW_OCCUPANCY",
                "severity": "WARNING",
                "message": f"Classroom occupancy is critically low at {pct}% ({count} students).",
                "suggestion": "Consider notifying faculty or rescheduling session.",
            })

        # Energy suggestion
        if count < 15:
            alerts.append({
                "type": "ENERGY_OPTIMIZATION",
                "severity": "INFO",
                "message": f"Only {count} students present.",
                "suggestion": "Recommend switching off two fan rows to conserve energy.",
            })

        # Room reallocation
        consecutive_low = self.get_consecutive_low_sessions(classroom, threshold_pct=40)
        if consecutive_low >= 5:
            alerts.append({
                "type": "ROOM_REALLOCATION",
                "severity": "WARNING",
                "message": f"{consecutive_low} consecutive sessions below 40% capacity.",
                "suggestion": "Consider merging with Section B or reallocating to a smaller room.",
            })

        return alerts

    def get_energy_suggestion(self, classroom: str = "ROOM-101") -> dict:
        latest = self.get_latest_count(classroom)
        count = latest["count"]
        suggestions = []
        if count < 15:
            suggestions.append("Switch off two fan rows.")
            suggestions.append("Dim lights in the rear half of the room.")
        elif count < 30:
            suggestions.append("Reduce AC to 50% capacity.")
        else:
            suggestions.append("All systems at full operation — appropriate for current attendance.")
        return {
            "student_count": count,
            "occupancy_pct": latest["occupancy_pct"],
            "suggestions": suggestions,
        }

    # ------------------------------------------------------------------
    # CSV Export (PPT spec: "Database: SQLite / CSV")
    # ------------------------------------------------------------------

    def export_attendance_csv(self, classroom: str = "ROOM-101", days: int = 7) -> str:
        """
        Exports attendance_log records for the last N days as a CSV string.
        PPT spec slide 3 — Database: SQLite / CSV lightweight storage.
        Returns CSV text ready to be sent as a file download response.
        """
        since = (datetime.now() - timedelta(days=days)).isoformat()
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT id, timestamp, classroom, count
                   FROM attendance_log
                   WHERE classroom = ? AND timestamp >= ?
                   ORDER BY timestamp ASC""",
                (classroom, since),
            ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["id", "timestamp", "classroom", "count", "occupancy_pct"])
        for r in rows:
            occ = round((r["count"] / self.capacity) * 100, 1)
            writer.writerow([r["id"], r["timestamp"], r["classroom"], r["count"], occ])
        return output.getvalue()

    def export_sessions_csv(self, classroom: str = "ROOM-101") -> str:
        """
        Exports all session records as a CSV string.
        PPT spec slide 3 — CSV export for lightweight record keeping.
        """
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT id, classroom, start_time, end_time,
                          duration_mins, avg_attendance, faculty
                   FROM sessions WHERE classroom = ?
                   ORDER BY start_time DESC""",
                (classroom,),
            ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "id", "classroom", "start_time", "end_time",
            "duration_mins", "avg_attendance", "faculty",
        ])
        for r in rows:
            writer.writerow([
                r["id"], r["classroom"], r["start_time"], r["end_time"],
                r["duration_mins"], r["avg_attendance"], r["faculty"],
            ])
        return output.getvalue()