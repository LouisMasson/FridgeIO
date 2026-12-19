"""Settings read from the environment. Never print stream_url: it may hold credentials."""
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    stream_url: str = field(default="rtsp://go2rtc:8554/frigo", repr=False)
    data_dir: Path = Path("data")
    buffer_seconds: float = 5.0       # pre-roll kept in memory
    process_fps: float = 8.0          # frames analysed per second
    motion_threshold: float = 0.04    # share of changed pixels in the zone (0..1)
    min_motion_seconds: float = 0.4   # shorter motion is ignored
    min_peak_motion: float = 0.3      # openings whose peak stays below this are discarded
    max_session_seconds: float = 30.0  # safety net when the door never looks closed again
    max_frames: int = 16              # images kept per opening, at most
    action_fps: float = 2.0           # candidate images per second during an opening
    rest_threshold: float = 0.88      # similarity to the resting zone above which the door is closed
    open_sharpness_ratio: float = 3.0  # this many times sharper than at rest: the shelves are visible
    rest_confirm_seconds: float = 1.5  # how long "door closed" must hold to end an opening
    reference_calm_seconds: float = 30.0  # stillness before the resting snapshot is refreshed
    retention_days: int = 14
    max_storage_mb: int = 2000        # oldest sessions are dropped above this size

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        values = {}
        for name, f in cls.__dataclass_fields__.items():
            raw = env.get(name.upper())
            if raw:
                values[name] = type(f.default)(raw)
        return cls(**values)
