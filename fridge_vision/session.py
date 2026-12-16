"""Session logic without any camera or real clock: trigger, frame selection, files, purge."""
import os
import shutil
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings
from .storage import SESSION_ID, write_json


@dataclass(frozen=True)
class Frame:
    ts: float  # epoch seconds
    jpeg: bytes
    sharpness: float


@dataclass(frozen=True)
class Session:
    started_at: float  # oldest pre-roll frame
    ended_at: float  # last frame with motion
    peak_motion: float
    frames: list[Frame]


def thin(frames: list[Frame], limit: int) -> list[Frame]:
    """Drop the blurrier frame of the closest pair until `limit` remain.

    The result stays in time order, sharp, and spread over time.
    """
    frames = list(frames)
    while len(frames) > max(1, limit):
        i = min(range(len(frames) - 1), key=lambda n: frames[n + 1].ts - frames[n].ts)
        del frames[i if frames[i].sharpness < frames[i + 1].sharpness else i + 1]
    return frames


class Recorder:
    """Turn (frame, motion score) pairs into sessions.

    Memory is bounded: `buffer_seconds` of pre-roll, `quiet_seconds` of calm frames and
    4 x `top_frames` candidates, however long the session lasts.
    """

    def __init__(self, settings: Settings):
        self.s = settings
        self.buffer: deque[Frame] = deque()  # frames seen while no session is open
        self.motion_since: float | None = None
        self.recording = False

    def add(self, frame: Frame, motion: float) -> Session | None:
        """Feed one frame. Return the session if this frame closes it."""
        moving = motion >= self.s.motion_threshold
        if self.recording:
            return self._record(frame, motion, moving)

        self.buffer.append(frame)
        while frame.ts - self.buffer[0].ts > self.s.buffer_seconds:
            self.buffer.popleft()
        if not moving:
            self.motion_since = None
            return None
        if self.motion_since is None:
            self.motion_since = frame.ts
            self.peak = 0.0
        self.peak = max(self.peak, motion)
        if frame.ts - self.motion_since >= self.s.min_motion_seconds:
            self._open(frame)
        return None

    def finish(self) -> Session | None:
        """Close the open session, if any (stream lost, shutdown, max duration, calm)."""
        session = None
        if self.recording:
            frames = thin(self.candidates, self.s.top_frames)
            session = Session(self.started_at, self.last_motion, self.peak, frames)
        # Calm frames that ended the session become the pre-roll of the next one.
        self.buffer = deque(self.calm if self.recording else ())
        self.recording = False
        self.motion_since = None
        return session

    def _open(self, frame: Frame) -> None:
        # The pre-roll mostly shows a still scene: cap its share of the final frames.
        before = [f for f in self.buffer if f.ts < self.motion_since]
        during = [f for f in self.buffer if f.ts >= self.motion_since]
        self.candidates = thin(before, self.s.top_frames // 4) + during
        self.started_at = self.buffer[0].ts
        self.last_motion = frame.ts
        self.calm: list[Frame] = []
        self.buffer.clear()
        self.recording = True

    def _record(self, frame: Frame, motion: float, moving: bool) -> Session | None:
        self.peak = max(self.peak, motion)
        # Calm frames only count if motion resumes: the still scene at the end is the
        # sharpest part of a session, and the least useful.
        self.calm.append(frame)
        if moving:
            self.last_motion = frame.ts
            self.candidates = thin(self.candidates + self.calm, 4 * self.s.top_frames)
            self.calm = []
        if (frame.ts - self.last_motion >= self.s.quiet_seconds
                or frame.ts - self.motion_since >= self.s.max_session_seconds):
            return self.finish()
        return None


def session_id(ts: float) -> str:
    ms = round(ts * 1000)
    date = datetime.fromtimestamp(ms // 1000, timezone.utc)
    return f"{date:%Y%m%d-%H%M%S}-{ms % 1000:03d}"


def save_session(data_dir: Path, session: Session) -> Path:
    """Write everything in data/.tmp, then rename: the page never sees a partial session."""
    sid = session_id(session.started_at)
    final = data_dir / "sessions" / sid
    tmp = data_dir / ".tmp" / sid
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True)
    try:
        frames = []
        for i, frame in enumerate(session.frames):
            name = f"frame-{i:02d}.jpg"
            (tmp / name).write_bytes(frame.jpeg)
            frames.append({"file": name, "ts": round(frame.ts, 3),
                           "sharpness": round(frame.sharpness, 1)})
        write_json(tmp / "session.json", {
            "id": sid,
            "started_at": round(session.started_at, 3),
            "ended_at": round(session.ended_at, 3),
            "peak_motion": round(session.peak_motion, 4),
            "frames": frames,
        })
        os.rename(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return final


def purge(data_dir: Path, retention_days: float, now: float, max_bytes: float = float("inf")) -> int:
    """Delete expired sessions, leftovers of interrupted writes, then the oldest sessions
    while they use more than `max_bytes`. Return the count.

    Only real directories named like a session are touched; links are never followed.
    """
    removed = 0
    kept = []
    for root in (data_dir / "sessions", data_dir / ".tmp"):
        if root.is_symlink() or not root.is_dir():
            continue
        for path in root.iterdir():
            if not SESSION_ID.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
                continue
            try:
                date = datetime.strptime(path.name[:15], "%Y%m%d-%H%M%S")
            except ValueError:
                continue  # right shape, impossible date: not ours
            if now - date.replace(tzinfo=timezone.utc).timestamp() > retention_days * 86400:
                shutil.rmtree(path)
                removed += 1
            else:
                size = sum(f.lstat().st_size for f in path.iterdir())
                kept.append((path.name, size, path))
    total = sum(size for _, size, _ in kept)
    for _, size, path in sorted(kept):
        if total <= max_bytes:
            break
        shutil.rmtree(path)
        total -= size
        removed += 1
    return removed
