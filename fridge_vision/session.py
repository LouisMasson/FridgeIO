"""Session logic without any camera or real clock: trigger, frame selection, files, purge."""
import os
import shutil
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings
from .storage import SESSION_ID, write_json


@dataclass(frozen=True)
class Frame:
    ts: float  # epoch seconds
    jpeg: bytes
    sharpness: float
    motion: float = 0.0  # share of changed pixels when this frame was captured


@dataclass(frozen=True)
class Session:
    started_at: float  # oldest pre-roll frame
    ended_at: float  # last frame with motion
    peak_motion: float
    frames: list[Frame]


def thin(frames: list[Frame], limit: int) -> list[Frame]:
    """Cut the list into `limit` equal parts and keep the sharpest frame of each.

    The result stays in time order, sharp, and spread over time.
    """
    limit, count = max(1, limit), len(frames)
    if count <= limit:
        return list(frames)
    parts = (frames[i * count // limit:(i + 1) * count // limit] for i in range(limit))
    return [max(part, key=lambda f: f.sharpness) for part in parts]


def select(before: list[Frame], during: list[Frame], after: list[Frame], limit: int,
           threshold: float) -> list[Frame]:
    """Choose the final images: a little context, then mostly the moments of activity.

    The scene before the opening and the closed door after it are always represented: they
    tell whether a product came in or out. A quarter of the remaining images is left
    to calm moments, so that a product held still to show its label is never dropped.
    """
    limit = max(1, limit)
    before = thin(before, limit // 8)
    after = after[-1:]
    active = [f for f in during if f.motion >= threshold]
    still = [f for f in during if f.motion < threshold]
    room = max(0, limit - len(before) - len(after))
    calm = min(len(still), room // 4)
    kept = thin(active, room - calm) if room > calm else []
    if room > len(kept):
        kept += thin(still, room - len(kept))
    return thin(sorted(before + kept + after, key=lambda f: f.ts), limit)


class Recorder:
    """Turn (frame, motion, rest) triples into sessions.

    `rest` is how similar the zone is to a slowly-refreshed resting snapshot
    (1.0 = door closed, 0.0 = shelves visible). An opening starts with the door, not with
    someone walking by; what they showed just before is kept. It ends when the door is closed again for
    `rest_confirm_seconds`, or after `max_session_seconds` as a safety net.
    Memory stays bounded: `buffer_seconds` of pre-roll, then one image per
    1 / `action_fps` second, for `max_session_seconds` at most.
    """

    def __init__(self, settings: Settings):
        self.s = settings
        self.buffer: deque[Frame] = deque()  # frames seen while no session is open
        self.preroll: list[Frame] = []       # scene before the opening
        self.candidates: list[Frame] = []    # sharpest frame of each time slot
        self.after: list[Frame] = []         # last frame with the door closed again
        self.motion_since: float | None = None
        self.opened_at = 0.0
        self.rest_since: float | None = None
        self.recording = False
        self.peak = 0.0
        self.started_at = 0.0
        self.last_motion = 0.0
        self.discarded = 0  # weak triggers dropped (peak below min_peak_motion)

    def add(self, frame: Frame, motion: float, rest: float = 0.0) -> Session | None:
        """Feed one frame. Return the session if this frame closes it."""
        moving = motion >= self.s.motion_threshold
        if self.recording:
            return self._record(frame, motion, moving, rest)

        self.buffer.append(frame)
        while frame.ts - self.buffer[0].ts > self.s.buffer_seconds:
            self.buffer.popleft()
        # The motion background needs seconds to forget the open door. A zone that looks
        # closed again must not start a new session.
        if not moving or rest >= self.s.rest_threshold:
            self.motion_since = None
            return None
        if self.motion_since is None:
            self.motion_since = frame.ts
            self.peak = 0.0
        self.peak = max(self.peak, motion)
        if frame.ts - self.motion_since >= self.s.min_motion_seconds:
            self._open(frame)
        return None

    def _open(self, frame: Frame) -> None:
        self.opened_at = self.motion_since
        # A label is often shown in front of the closed door: it belongs to the action.
        self.motion_since = next(f.ts for f in self.buffer if f.motion >= self.s.motion_threshold)
        before = [f for f in self.buffer if f.ts < self.motion_since]
        during = [f for f in self.buffer if f.ts >= self.motion_since]
        self.preroll = thin(before, self.s.max_frames // 4)
        self.candidates = []
        for f in during:
            self._keep(f)
        self.started_at = self.buffer[0].ts if self.buffer else frame.ts
        self.last_motion = frame.ts
        self.rest_since = None
        self.buffer.clear()
        self.recording = True

    def _keep(self, frame: Frame) -> None:
        """Keep the sharpest frame of each slot, with the strongest motion seen in it."""
        def slot(f: Frame) -> int:
            return int((f.ts - self.motion_since) * self.s.action_fps)
        if self.candidates and slot(self.candidates[-1]) == slot(frame):
            other = self.candidates.pop()
            best = frame if frame.sharpness > other.sharpness else other
            frame = replace(best, motion=max(frame.motion, other.motion))
        self.candidates.append(frame)

    def _record(self, frame: Frame, motion: float, moving: bool, rest: float) -> Session | None:
        self.peak = max(self.peak, motion)
        if moving:
            self.last_motion = frame.ts
        if rest >= self.s.rest_threshold:
            self.after = [frame]  # nothing to see: one image is enough
            if self.rest_since is None:
                self.rest_since = frame.ts
        else:
            self._keep(frame)
            self.rest_since = None
        if (self.rest_since is not None and frame.ts - self.rest_since >= self.s.rest_confirm_seconds
                or frame.ts - self.opened_at >= self.s.max_session_seconds):
            return self.finish()
        return None

    def finish(self) -> Session | None:
        """Close the open session, if any (stream lost, shutdown, door closed, max duration)."""
        session = None
        if self.recording:
            if self.peak < self.s.min_peak_motion:
                self.discarded += 1  # the door never really opened: no images kept
            else:
                frames = select(self.preroll, self.candidates, self.after, self.s.max_frames,
                                self.s.motion_threshold)
                session = Session(self.started_at, self.last_motion, self.peak, frames)
        self.preroll, self.candidates, self.after = [], [], []
        self.buffer.clear()
        self.recording = False
        self.motion_since = None
        self.rest_since = None
        self.peak = 0.0
        return session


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
