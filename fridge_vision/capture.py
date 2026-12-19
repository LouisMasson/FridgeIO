"""Capture loop: read the stream, detect motion in the zone, save sessions.

Run with `python -m fridge_vision.capture`. The stream URL may hold credentials: never log
it, nor the text of an exception that may contain it.
"""
import logging
import math
import os
import signal
import threading
import time
import traceback

# Must be set before cv2 is imported. FFmpeg can print the URL on stderr, so keep it quiet (-8).
os.environ["OPENCV_FFMPEG_LOGLEVEL"] = "-8"
os.environ["OPENCV_LOG_LEVEL"] = "SILENT"
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
for _name in ("OPENCV_FFMPEG_DEBUG", "OPENCV_VIDEOIO_DEBUG", "OPENCV_VIDEOCAPTURE_DEBUG"):
    os.environ.pop(_name, None)

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from .config import Settings  # noqa: E402
from .session import Frame, Recorder, purge, save_session  # noqa: E402
from .storage import Roi, is_paused, load_roi, write_bytes, write_json  # noqa: E402

log = logging.getLogger("fridge_vision.capture")

OPEN_TIMEOUT_MS = 8000  # both stay under the 10 s Docker leaves before killing
READ_TIMEOUT_MS = 5000
MAX_RETRY_SECONDS = 30.0
STATUS_SECONDS = 2.0
PURGE_SECONDS = 600.0
JPEG_QUALITY = 92
ANALYSIS_SIZE = 320  # longest side of the zone when looking for motion
PIXEL_DELTA = 20  # grey levels (0..255) for a pixel to count as changed
REFERENCE_MAX_AGE = 600.0  # seconds without images before the closed door is learnt again
BACKGROUND_SECONDS = 8.0  # time constant: a new light level is absorbed in 10 to 20 s


def crop_gray(image: np.ndarray, roi: Roi) -> np.ndarray:
    height, width = image.shape[:2]
    x, y = int(roi.x * width), int(roi.y * height)
    w, h = max(1, round(roi.w * width)), max(1, round(roi.h * height))
    return cv2.cvtColor(image[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)


def sharpness(gray: np.ndarray) -> float:
    """Variance of the Laplacian: the higher, the sharper."""
    _, deviation = cv2.meanStdDev(cv2.Laplacian(gray, cv2.CV_16S))
    return float(deviation[0, 0] ** 2)


class MotionDetector:
    """Share of pixels that differ from a slowly adapting background."""

    def __init__(self):
        self.background = None
        self.ts = 0.0

    def score(self, gray: np.ndarray, ts: float) -> float:
        scale = ANALYSIS_SIZE / max(gray.shape)
        if scale < 1:
            size = [max(1, round(side * scale)) for side in gray.shape[::-1]]
            gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(gray, (5, 5), 0).astype(np.float32)
        if self.background is None or self.background.shape != small.shape:
            self.background, self.ts = small, ts
            return 0.0
        changed = float(np.mean(np.abs(small - self.background) > PIXEL_DELTA))
        # Always adapt, even during motion: a lasting light change must fade out.
        alpha = 1 - math.exp(-max(0.0, ts - self.ts) / BACKGROUND_SECONDS)
        cv2.accumulateWeighted(small, self.background, alpha)
        self.ts = ts
        return changed


class RestingReference:
    """Slow snapshot of the zone at rest (door closed), used to end an opening.

    Unlike the motion background (which adapts in ~8 s), this reference only
    refreshes after `calm_seconds` of stillness, so a lingering person or a quick
    light change does not move it. `similarity` is 1.0 for the closed door, a little
    less with someone standing in front of it, and 0.0 once the shelves are visible:
    they hold many more details than the door, whoever stands in the zone.
    """

    def __init__(self, calm_seconds: float, open_sharpness_ratio: float = 3.0):
        self.calm_seconds = calm_seconds
        self.ratio = open_sharpness_ratio
        self.snapshot: np.ndarray | None = None  # small gray float32
        self.sharpness = 0.0  # of the snapshot, at full size
        self.ts = 0.0
        self.calm_since: float | None = None  # set when stillness begins, None while moving

    def similarity(self, gray: np.ndarray, ts: float, moving: bool) -> float:
        if moving:
            self.calm_since = None
        elif self.calm_since is None:
            self.calm_since = ts
        self.ts = ts
        small, details = self._small(gray), sharpness(gray)
        calm = self.calm_since is not None and ts - self.calm_since >= self.calm_seconds
        if self.snapshot is None or calm:  # a lasting light change is absorbed here
            self.snapshot, self.sharpness = small, details
        if details > self.ratio * max(self.sharpness, 1.0):
            return 0.0
        diff = float(np.mean(np.abs(small - self.snapshot)))
        return float(np.clip(1.0 - diff / 255.0, 0.0, 1.0))

    @staticmethod
    def _small(gray: np.ndarray) -> np.ndarray:
        scale = ANALYSIS_SIZE / max(gray.shape)
        if scale < 1:
            size = [max(1, round(side * scale)) for side in gray.shape[::-1]]
            gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(gray, (5, 5), 0).astype(np.float32)


class Capture:
    def __init__(self, settings: Settings, clock=time.time):
        self.s = settings
        self.clock = clock
        self.stop = threading.Event()
        self.next_purge = 0.0
        self.roi: Roi | None = None
        self.reference: RestingReference | None = None

    def resting(self, roi: Roi) -> RestingReference:
        """Keep the closed door in memory when the stream drops, maybe while the door is open."""
        stale = self.reference and self.clock() - self.reference.ts > REFERENCE_MAX_AGE
        if self.reference is None or self.roi != roi or stale:
            self.roi = roi
            self.reference = RestingReference(self.s.reference_calm_seconds, self.s.open_sharpness_ratio)
        self.reference.calm_since = None
        return self.reference

    def run(self) -> None:
        retry = 1.0
        while not self.stop.is_set():
            if is_paused(self.s.data_dir):
                self.pause()
                continue
            received = False
            try:
                received = self.stream()
            except Exception as error:  # keep the service alive, hide the message
                where = traceback.extract_tb(error.__traceback__)[-1]
                log.error("capture failed: %s at %s:%s", type(error).__name__,
                          os.path.basename(where.filename), where.lineno)
            if received:
                retry = 1.0
            self.housekeeping(connected=False)
            if self.stop.is_set():
                break
            if is_paused(self.s.data_dir):
                continue
            log.warning("stream unavailable, retrying in %.0f s", retry)
            deadline = time.monotonic() + retry
            while (left := deadline - time.monotonic()) > 0:
                if self.stop.wait(min(left, STATUS_SECONDS)):
                    break
                self.housekeeping(connected=False)
            retry = min(retry * 2, MAX_RETRY_SECONDS)
        log.info("stopped")

    def pause(self) -> None:
        """Nothing is read nor kept until the page resumes the capture."""
        log.info("capture paused")
        while is_paused(self.s.data_dir) and not self.stop.is_set():
            self.attempt("remove latest.jpg", (self.s.data_dir / "latest.jpg").unlink, True)
            self.housekeeping(connected=False)
            self.stop.wait(STATUS_SECONDS)
        if not self.stop.is_set():
            log.info("capture resumed")

    def stream(self) -> bool:
        """Read one connection until it ends. Return True if it delivered frames."""
        capture = cv2.VideoCapture(self.s.stream_url, cv2.CAP_FFMPEG, [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, OPEN_TIMEOUT_MS,
            cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS,
        ])
        recorder = Recorder(self.s)
        try:
            return self._read(capture, recorder)
        finally:
            capture.release()
            if not is_paused(self.s.data_dir):  # a pause also drops the opening in progress
                self.save(recorder.finish())

    def _read(self, capture, recorder: Recorder) -> bool:
        detector, roi = MotionDetector(), load_roi(self.s.data_dir)
        reference = self.resting(roi)
        interval = 1 / self.s.process_fps
        last = due = next_status = peak = 0.0
        discarded = 0
        received = False
        # Grab every frame so that no delay builds up, but convert only those analysed.
        while not self.stop.is_set() and capture.grab():
            now = self.clock()
            if now < last:
                log.warning("clock moved backwards, restarting the stream")
                break
            last = now
            if now < due:
                continue
            due = max(due + interval, now)
            ok, image = capture.retrieve()
            if not ok:
                continue
            ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
            if not ok:
                continue
            if not received:
                received = True
                log.info("stream connected, %dx%d", image.shape[1], image.shape[0])

            gray = crop_gray(image, roi)
            motion = detector.score(gray, now)
            rest = reference.similarity(gray, now, motion >= self.s.motion_threshold)
            frame = Frame(now, jpeg.tobytes(), sharpness(gray), motion)
            self.save(recorder.add(frame, motion, rest))
            if recorder.discarded != discarded:
                discarded = recorder.discarded
                log.info("ignored %d trigger(s) below the minimum peak motion", discarded)

            peak = max(peak, motion)
            if now >= next_status:
                next_status = now + STATUS_SECONDS
                if is_paused(self.s.data_dir):
                    break
                self.attempt("write latest.jpg", write_bytes,
                             self.s.data_dir / "latest.jpg", frame.jpeg)
                self.housekeeping(connected=True, motion=peak)
                peak = 0.0
                new_roi = load_roi(self.s.data_dir)
                if new_roi != roi:
                    log.info("detection zone changed")
                    detector, roi = MotionDetector(), new_roi
                    reference = self.resting(roi)
        return received

    def housekeeping(self, connected: bool, motion: float = 0.0) -> None:
        now = self.clock()
        self.attempt("write status.json", write_json, self.s.data_dir / "status.json",
                     {"connected": connected, "updated_at": now, "motion": round(motion, 4)})
        if now >= self.next_purge:
            self.next_purge = now + PURGE_SECONDS
            removed = self.attempt("purge sessions", purge, self.s.data_dir,
                                   self.s.retention_days, now, self.s.max_storage_mb * 1e6)
            if removed:
                log.info("purged %d old sessions", removed)

    def save(self, session) -> None:
        if session is None:
            return
        path = self.attempt("save session", save_session, self.s.data_dir, session)
        if path:
            log.info("session %s saved, %d frames, peak motion %.2f",
                     path.name, len(session.frames), session.peak_motion)

    def attempt(self, what: str, action, *args):
        """A full disk or a permission error must not stop the capture."""
        try:
            return action(*args)
        except OSError as error:
            log.error("could not %s: %s (errno %s)", what, type(error).__name__, error.errno)
            return None


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    service = Capture(Settings.from_env())
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: service.stop.set())
    service.run()


if __name__ == "__main__":
    main()
