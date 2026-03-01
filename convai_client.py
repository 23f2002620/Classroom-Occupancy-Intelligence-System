"""
convai_client.py — Convai API Integration Client
=================================================
Connects to Convai's cloud API to:
  1. Verify the character exists
  2. Register / sync Knowledge Base actions pointing to our live Flask endpoints
  3. Provide the embed snippet for the dashboard

Convai docs: https://docs.convai.com
API base:    https://api.convai.com

All credentials come from environment variables — nothing hardcoded.
"""

import os
import json
import logging
import requests
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

CONVAI_API_BASE = "https://api.convai.com"


# ---------------------------------------------------------------------------
# Config — read entirely from environment
# ---------------------------------------------------------------------------

@dataclass
class ConvaiConfig:
    api_key:      str = field(default_factory=lambda: os.getenv("CONVAI_API_KEY", ""))
    character_id: str = field(default_factory=lambda: os.getenv("CONVAI_CHARACTER_ID", ""))
    # Public URL where Convai can reach our Flask server
    # e.g. https://yourserver.com  or  http://192.168.1.10:5000
    server_url:   str = field(default_factory=lambda: os.getenv("CONVAI_SERVER_URL", "http://localhost:5000"))

    def validate(self) -> bool:
        missing = [k for k, v in {
            "CONVAI_API_KEY":      self.api_key,
            "CONVAI_CHARACTER_ID": self.character_id,
            "CONVAI_SERVER_URL":   self.server_url,
        }.items() if not v]
        if missing:
            logger.warning(
                f"Convai integration disabled — missing env vars: {', '.join(missing)}. "
                f"Set them in .env to enable the live Convai widget."
            )
            return False
        return True


# ---------------------------------------------------------------------------
# Knowledge actions we register with Convai
# Each maps a faculty question intent → our Flask endpoint
# ---------------------------------------------------------------------------

def build_knowledge_actions(server_url: str) -> list[dict]:
    """
    Builds the list of Convai Knowledge Base actions pointing to our live API.
    server_url must be reachable by Convai's cloud (use ngrok for local dev).
    """
    base = server_url.rstrip("/")
    return [
        {
            "name": "get_live_attendance",
            "url": f"{base}/live_attendance",
            "method": "GET",
            "description": (
                "Fetch the real-time student count and occupancy percentage in the classroom. "
                "Call this when the faculty asks how many students are present, current count, "
                "or who is in the room right now."
            ),
            "response_mapping": {
                "count":         "data.count",
                "live_count":    "data.live_count",
                "occupancy_pct": "data.occupancy_pct",
                "classroom":     "data.classroom",
                "capacity":      "data.capacity",
                "timestamp":     "data.timestamp",
            },
        },
        {
            "name": "get_today_stats",
            "url": f"{base}/session_stats",
            "method": "GET",
            "description": (
                "Fetch today's attendance statistics: average count, peak count, number of readings. "
                "Call when faculty asks about today's performance, average, or daily summary."
            ),
            "response_mapping": {
                "avg":      "data.today.avg",
                "peak":     "data.today.peak",
                "readings": "data.today.readings",
                "date":     "data.today.date",
            },
        },
        {
            "name": "get_weekly_trends",
            "url": f"{base}/weekly_trends",
            "method": "GET",
            "description": (
                "Fetch the last 7 days of daily average attendance with percentage change. "
                "Call when faculty asks about weekly trends, growth, decline, or multi-day patterns."
            ),
            "response_mapping": {
                "trends":   "data.trends",
                "capacity": "data.capacity",
            },
        },
        {
            "name": "get_active_alerts",
            "url": f"{base}/alerts",
            "method": "GET",
            "description": (
                "Fetch active alerts: low occupancy warnings, energy optimization notices, "
                "and room reallocation recommendations. "
                "Call when faculty asks about alerts, warnings, problems, or if everything is OK."
            ),
            "response_mapping": {
                "alert_count": "data.alert_count",
                "alerts":      "data.alerts",
            },
        },
        {
            "name": "get_energy_suggestion",
            "url": f"{base}/energy_suggestion",
            "method": "GET",
            "description": (
                "Fetch energy optimization suggestions based on current student count. "
                "Call when faculty asks about energy, fans, lights, power saving, or electricity."
            ),
            "response_mapping": {
                "student_count": "data.student_count",
                "occupancy_pct": "data.occupancy_pct",
                "suggestions":   "data.suggestions",
            },
        },
        {
            "name": "ask_aria_natural",
            "url": f"{base}/convai/ask",
            "method": "POST",
            "description": (
                "Send any natural language classroom question and receive a ready-to-speak answer. "
                "Use this as the fallback for any question not handled by the specific actions above. "
                "The server resolves intent and fetches live data from the database automatically."
            ),
            "body": {"question": "{{USER_QUERY}}"},
            "response_mapping": {
                "answer": "data.answer",
                "intent": "data.intent",
            },
        },
    ]


# ---------------------------------------------------------------------------
# Convai API Client
# ---------------------------------------------------------------------------

class ConvaiClient:
    """
    Thin wrapper around Convai's REST API.
    Registers knowledge actions on startup so the character can call our endpoints.
    """

    def __init__(self, config: ConvaiConfig):
        self.cfg = config
        self._headers = {
            "CONVAI-API-KEY": self.cfg.api_key,
            "Content-Type":   "application/json",
        }

    # ------------------------------------------------------------------
    # Character info
    # ------------------------------------------------------------------

    def get_character(self) -> Optional[dict]:
        """Fetch character details from Convai."""
        try:
            r = requests.get(
                f"{CONVAI_API_BASE}/character/get",
                headers=self._headers,
                params={"charID": self.cfg.character_id},
                timeout=10,
            )
            r.raise_for_status()
            data = r.json()
            logger.info(f"Convai character loaded: {data.get('character_name', self.cfg.character_id)}")
            return data
        except requests.RequestException as e:
            logger.error(f"Failed to fetch Convai character: {e}")
            return None

    # ------------------------------------------------------------------
    # Knowledge Base / Actions
    # ------------------------------------------------------------------

    def register_actions(self) -> bool:
        """
        Push our Flask endpoint actions into the Convai character's knowledge base.
        This replaces any existing actions registered under the same names,
        so it's safe to call on every server startup.
        """
        actions = build_knowledge_actions(self.cfg.server_url)

        success_count = 0
        for action in actions:
            try:
                payload = {
                    "charID": self.cfg.character_id,
                    "action": action,
                }
                r = requests.post(
                    f"{CONVAI_API_BASE}/character/knowledge-bank/update",
                    headers=self._headers,
                    json=payload,
                    timeout=10,
                )
                if r.status_code in (200, 201):
                    logger.info(f"  ✅ Registered Convai action: {action['name']}")
                    success_count += 1
                else:
                    logger.warning(
                        f"  ⚠️  Action '{action['name']}' responded {r.status_code}: {r.text[:120]}"
                    )
            except requests.RequestException as e:
                logger.error(f"  ❌ Failed to register '{action['name']}': {e}")

        logger.info(f"Convai actions: {success_count}/{len(actions)} registered.")
        return success_count > 0

    # ------------------------------------------------------------------
    # Backstory / Persona sync
    # ------------------------------------------------------------------

    def sync_persona(self, persona: str) -> bool:
        """Push the ARIA persona backstory to the Convai character."""
        try:
            r = requests.post(
                f"{CONVAI_API_BASE}/character/update",
                headers=self._headers,
                json={
                    "charID":    self.cfg.character_id,
                    "backstory": persona,
                },
                timeout=10,
            )
            r.raise_for_status()
            logger.info("Convai persona synced.")
            return True
        except requests.RequestException as e:
            logger.warning(f"Persona sync skipped: {e}")
            return False

    # ------------------------------------------------------------------
    # Embed snippet (injected into dashboard template)
    # ------------------------------------------------------------------

    def embed_snippet(self) -> str:
        """
        Returns the HTML snippet to embed the Convai voice/chat widget.
        This goes inside dashboard.html where the ARIA panel is.
        """
        return f"""
<!-- Convai Embedded Widget — ARIA -->
<script src="https://unpkg.com/@convai-platform/embed@latest/dist/convai-embed.umd.js"></script>
<convai-widget
  character-id="{self.cfg.character_id}"
  api-key="{self.cfg.api_key}"
  style="width:100%;height:100%;border-radius:inherit;"
  welcome-message="Hi! I'm ARIA, your classroom AI. Ask me about attendance, trends, or energy."
  theme="dark"
  show-subtitles="true"
></convai-widget>
""".strip()


# ---------------------------------------------------------------------------
# Bootstrap helper — called from app.py on startup
# ---------------------------------------------------------------------------

def init_convai(persona: str) -> Optional[ConvaiClient]:
    """
    Initialises the Convai client, verifies the character, syncs persona,
    and registers all knowledge actions pointing to our Flask endpoints.

    Returns the client if setup succeeded, None if credentials are missing
    (server still runs fine without Convai — dashboard fallback chat is used).
    """
    cfg = ConvaiConfig()
    if not cfg.validate():
        return None

    client = ConvaiClient(cfg)

    char = client.get_character()
    if not char:
        logger.error("Could not reach Convai API. Widget will not be active.")
        return None

    client.sync_persona(persona)
    client.register_actions()

    logger.info(
        f"Convai integration active — character: {char.get('character_name', cfg.character_id)}, "
        f"server: {cfg.server_url}"
    )
    return client
