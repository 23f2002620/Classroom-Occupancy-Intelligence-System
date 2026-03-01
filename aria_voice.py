"""
aria_voice.py — Convai REST API Integration
============================================
Calls POST https://api.convai.com/character/getResponse
Enriches the question with live DB context before sending.

Audio fix: Convai returns base64-encoded WAV audio.
We pass it directly to the browser's Web Audio API via decodeAudioData().
"""

import os
import logging
import requests

logger = logging.getLogger(__name__)

CONVAI_API_URL = "https://api.convai.com/character/getResponse"


class AriaVoice:
    def __init__(self):
        self.api_key      = os.getenv("CONVAI_API_KEY", "").strip()
        self.character_id = os.getenv("CONVAI_CHARACTER_ID", "").strip()
        self.enabled      = bool(self.api_key and self.character_id)

        if not self.enabled:
            logger.warning(
                "AriaVoice: CONVAI_API_KEY or CONVAI_CHARACTER_ID not set — "
                "text-only fallback active."
            )
        else:
            logger.info(f"AriaVoice ready — character: {self.character_id}")

    def speak(self, text: str, session_id: str = "-1") -> dict:
        """
        Send text to Convai, get back text + base64 WAV audio.

        Convai getResponse endpoint:
          Request:  userText, charID, sessionID, voiceResponse=True
          Response: { text, audio (base64 WAV string), sessionID }

        The "audio" field is a base64-encoded WAV file that the browser
        plays via WebAudio API's decodeAudioData().
        """
        if not self.enabled:
            return self._disabled(session_id)

        try:
            resp = requests.post(
                CONVAI_API_URL,
                headers={"CONVAI-API-KEY": self.api_key},
                data={
                    "userText"     : text,
                    "charID"       : self.character_id,
                    "sessionID"    : session_id,
                    "voiceResponse": "True",
                },
                timeout=25,
            )
            resp.raise_for_status()
            data = resp.json()
            logger.debug(f"Convai response keys: {list(data.keys())}")

            audio_b64 = data.get("audio") or ""

            # Sanity check — Convai occasionally returns an error string instead
            if audio_b64 and len(audio_b64) < 10:
                logger.warning(f"Short audio field, likely error: {audio_b64!r}")
                audio_b64 = ""

            reply_text = data.get("text", "").strip()
            new_sid    = data.get("sessionID", session_id)

            if not reply_text:
                logger.warning("Convai returned empty text")

            return {
                "text"      : reply_text,
                "audio_b64" : audio_b64,
                "session_id": new_sid,
                "ok"        : True,
                "error"     : "",
            }

        except requests.Timeout:
            logger.error("Convai timeout after 25s")
            return self._err(session_id, "Convai timed out. Try again.")

        except requests.HTTPError as e:
            body = e.response.text[:300] if e.response else ""
            logger.error(f"Convai HTTP {e.response.status_code}: {body}")
            return self._err(
                session_id,
                f"Convai HTTP {e.response.status_code}. Check API key and character ID."
            )

        except Exception as e:
            logger.error(f"Convai error: {e}")
            return self._err(session_id, str(e))

    def _disabled(self, session_id):
        return {"text":"","audio_b64":"","session_id":session_id,"ok":False,
                "error":"Set CONVAI_API_KEY and CONVAI_CHARACTER_ID in .env"}

    def _err(self, session_id, msg):
        return {"text":"","audio_b64":"","session_id":session_id,"ok":False,"error":msg}
