"""Settings read from the environment. Never print stream_url: it may hold credentials."""
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    stream_url: str = field(default="rtsp://go2rtc:8554/frigo", repr=False)
    data_dir: Path = Path("data")
    buffer_seconds: float = 5.0      # pre-roll kept in memory
    process_fps: float = 8.0         # frames analysed per second
    motion_threshold: float = 0.04   # share of changed pixels in the zone (0..1)
    min_motion_seconds: float = 0.4  # shorter motion is ignored
    quiet_seconds: float = 3.0       # session ends after this long without motion
    max_session_seconds: float = 60.0
    top_frames: int = 8
    retention_days: int = 14
    max_storage_mb: int = 2000       # oldest sessions are dropped above this size

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        values = {}
        for name, f in cls.__dataclass_fields__.items():
            raw = env.get(name.upper())
            if raw:
                values[name] = type(f.default)(raw)
        return cls(**values)
