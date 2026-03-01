"""
detection.py - YOLO-based Person Detection Module
Processes webcam frames in real-time, counts persons only.
No video stored. No faces tracked. Privacy-first.
"""

import cv2
import time
import threading
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

# Try to import ultralytics YOLO; fall back to a mock for environments without GPU/model
try:
    from ultralytics import YOLO
    YOLO_AVAILABLE = True
except ImportError:
    YOLO_AVAILABLE = False
    logger.warning("ultralytics not installed. Running in SIMULATION mode.")


class MockYOLO:
    """Simulates YOLO output for demo / CI environments without a GPU or model file."""
    import random as _random

    def __call__(self, frame, verbose=False):
        import random
        count = random.randint(10, 45)

        class FakeBox:
            def __init__(self, cls_list):
                self.cls = cls_list

        class FakeResult:
            def __init__(self, count):
                import torch
                try:
                    self.boxes = FakeBox([torch.tensor(0.0)] * count)
                except Exception:
                    self.boxes = FakeBox(list(range(count)))

        return [FakeResult(count)]


class PersonDetector:
    """
    Wraps YOLO to detect persons only.
    Fires a callback with the live count every `interval` seconds.
    Stores NOTHING — only the integer count is forwarded.
    """

    PERSON_CLASS_ID = 0  # COCO class 0 = person

    def __init__(self, model_path: str = "yolov8n.pt", interval: float = 10.0):
        self.interval = interval
        self._stop_event = threading.Event()
        # FIX: Use Optional[threading.Thread] instead of threading.Thread | None
        # for Python 3.9 compatibility
        self._thread: Optional[threading.Thread] = None
        self._callbacks: list = []
        self.latest_count: int = 0
        self.frame_count: int = 0

        if YOLO_AVAILABLE:
            logger.info(f"Loading YOLO model: {model_path}")
            self.model = YOLO(model_path)
        else:
            logger.info("Using MockYOLO (simulation mode)")
            self.model = MockYOLO()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_callback(self, fn):
        """Register a function(count: int, timestamp: datetime) called on each interval."""
        self._callbacks.append(fn)

    def start(self, camera_index: int = 0):
        """Start detection loop in a background thread."""
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, args=(camera_index,), daemon=True
        )
        self._thread.start()
        logger.info("Detection thread started.")

    def stop(self):
        """Gracefully stop the detection loop."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        logger.info("Detection thread stopped.")

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _detect_persons(self, frame) -> int:
        results = self.model(frame, verbose=False)
        count = 0
        for result in results:
            for cls in result.boxes.cls:
                try:
                    if int(cls) == self.PERSON_CLASS_ID:
                        count += 1
                except Exception:
                    pass
        return count

    def _run(self, camera_index: int):
        cap = cv2.VideoCapture(camera_index)
        if not cap.isOpened():
            logger.warning(f"Cannot open camera {camera_index}. Using simulation.")
            self._run_simulation()
            return

        last_log = time.time()

        try:
            while not self._stop_event.is_set():
                ret, frame = cap.read()
                if not ret:
                    logger.warning("Frame read failed, retrying...")
                    time.sleep(0.5)
                    continue

                self.frame_count += 1
                self.latest_count = self._detect_persons(frame)

                now = time.time()
                if now - last_log >= self.interval:
                    self._fire_callbacks(self.latest_count)
                    last_log = now

                # Small sleep to prevent CPU spin
                time.sleep(0.05)
        finally:
            cap.release()

    def _run_simulation(self):
        """Fallback: simulate counts without a real camera."""
        import random
        last_log = time.time()
        while not self._stop_event.is_set():
            self.latest_count = random.randint(10, 45)
            now = time.time()
            if now - last_log >= self.interval:
                self._fire_callbacks(self.latest_count)
                last_log = now
            time.sleep(1)

    def _fire_callbacks(self, count: int):
        ts = datetime.now()
        for fn in self._callbacks:
            try:
                fn(count, ts)
            except Exception as e:
                logger.error(f"Callback error: {e}")