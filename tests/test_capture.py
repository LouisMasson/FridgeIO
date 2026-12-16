import itertools
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from fridge_vision import capture
from fridge_vision.capture import Capture, MotionDetector, crop_gray, sharpness
from fridge_vision.config import Settings
from fridge_vision.session import Frame, Recorder, Session, purge, save_session, session_id, thin
from fridge_vision.storage import SESSION_ID, Roi, read_json, save_roi

T0 = 1_700_000_000.0  # 2023-11-14 22:13:20 UTC
FPS = 8
SECRET = "hunter2"


def feed(recorder, start, seconds, motion, sharp=lambda i: 10.0):
    """Feed frames at 8 fps. Return (sessions, next timestamp)."""
    sessions = []
    count = round(seconds * FPS)
    for i in range(count):
        session = recorder.add(Frame(start + i / FPS, b"jpeg", sharp(i)), motion)
        if session:
            sessions.append(session)
    return sessions, start + count / FPS


def scene(width=640, height=360):
    """Textured still image."""
    rng = np.random.default_rng(1)
    small = rng.integers(60, 180, (height // 20, width // 20, 3), dtype=np.uint8)
    return cv2.resize(small, (width, height), interpolation=cv2.INTER_NEAREST)


def scores(images, roi=Roi(), fps=FPS):
    detector = MotionDetector()
    return [detector.score(crop_gray(img, roi), T0 + i / fps) for i, img in enumerate(images)]


# --- state machine ---

def test_triggers_with_preroll_and_closes_after_quiet():
    recorder = Recorder(Settings())
    _, t = feed(recorder, T0, 10, 0.0)
    onset = t
    sessions, t = feed(recorder, t, 2, 0.3)
    assert sessions == [] and recorder.recording
    last_motion = t - 1 / FPS
    sessions, _ = feed(recorder, t, 5, 0.0)

    [session] = sessions
    assert not recorder.recording
    assert 4.5 <= onset - session.started_at <= 5.0
    assert session.ended_at == last_motion
    assert session.peak_motion == 0.3
    assert len(session.frames) == 8
    times = [f.ts for f in session.frames]
    assert times == sorted(times)
    assert 1 <= sum(ts < onset for ts in times) <= 2  # pre-roll, without crowding out the action
    assert times[-1] <= last_motion


def test_short_or_weak_motion_is_ignored():
    recorder = Recorder(Settings())
    t = T0
    for _ in range(20):
        for seconds, motion in ((0.25, 0.5), (0.5, 0.0), (2, 0.03)):
            sessions, t = feed(recorder, t, seconds, motion)
            assert sessions == [] and not recorder.recording


def test_brief_calm_does_not_split_a_session():
    recorder = Recorder(Settings())
    closed = []
    t = T0
    for seconds, motion in ((2, 0.3), (2, 0.0), (2, 0.3), (4, 0.0)):
        sessions, t = feed(recorder, t, seconds, motion)
        closed += sessions
    assert len(closed) == 1


def test_max_duration_and_bounded_memory():
    recorder = Recorder(Settings())
    sessions, most = [], 0
    for i in range(61 * FPS):
        session = recorder.add(Frame(T0 + i / FPS, b"jpeg", float(i % 7)), 0.9)
        sessions += [session] if session else []
        if recorder.recording:
            most = max(most, len(recorder.candidates) + len(recorder.calm) + len(recorder.buffer))
    [session] = sessions
    assert session.ended_at - session.started_at == 60
    assert most <= 32
    gaps = np.diff([f.ts for f in session.frames])
    assert len(session.frames) == 8 and gaps.max() < 30


def test_idle_buffer_is_bounded_by_time():
    recorder = Recorder(Settings(buffer_seconds=5))
    feed(recorder, T0, 60, 0.0)
    assert recorder.buffer[-1].ts - recorder.buffer[0].ts == 5


def test_finish_keeps_an_interrupted_session():
    recorder = Recorder(Settings())
    assert recorder.finish() is None
    feed(recorder, T0, 1, 0.3)
    assert recorder.finish().frames
    assert recorder.finish() is None


def test_thin_keeps_sharp_frames_spread_over_time():
    # One sharp frame per second, surrounded by blurry ones.
    frames = [Frame(T0 + i / FPS, b"", 100.0 if i % FPS == 4 else 1.0) for i in range(8 * FPS)]
    kept = thin(frames, 8)
    assert [f.sharpness for f in kept] == [100.0] * 8
    assert np.allclose(np.diff([f.ts for f in kept]), 1.0)
    assert thin(frames[:3], 8) == frames[:3]


# --- image analysis ---

def test_sensor_noise_is_ignored():
    rng = np.random.default_rng(2)
    images = [np.clip(scene() + rng.normal(0, 6, (360, 640, 3)), 0, 255).astype(np.uint8)
              for _ in range(16)]
    assert max(scores(images)) < Settings().motion_threshold


def test_motion_counts_only_inside_the_zone():
    images = []
    for i in range(16):
        image = scene()
        cv2.rectangle(image, (10 + i * 8, 50), (110 + i * 8, 250), (255, 255, 255), -1)
        images.append(image)  # moves within the left half
    assert max(scores(images, Roi(0, 0, 0.5, 1))) > Settings().motion_threshold
    assert max(scores(images, Roi(0.5, 0, 0.5, 1))) == 0


def test_lasting_light_change_is_absorbed():
    bright = np.clip(scene().astype(int) + 70, 0, 255).astype(np.uint8)
    result = scores([scene()] * 8 + [bright] * (20 * FPS))
    assert result[8] > 0.9
    assert max(result[-5 * FPS:]) < Settings().motion_threshold


def test_sharpness_ranks_a_blurred_image_lower():
    gray = crop_gray(scene(), Roi())
    assert sharpness(gray) > 2 * sharpness(cv2.GaussianBlur(gray, (9, 9), 0))


# --- files ---

def test_saved_session_format(tmp_path):
    session = Session(T0 + 0.1234, T0 + 4, 0.5, [Frame(T0 + 1, b"a", 3.0), Frame(T0 + 2, b"b", 4.0)])
    path = save_session(tmp_path, session)
    assert path == tmp_path / "sessions" / "20231114-221320-123"
    assert SESSION_ID.fullmatch(path.name)
    assert sorted(p.name for p in path.iterdir()) == ["frame-00.jpg", "frame-01.jpg", "session.json"]
    assert (path / "frame-01.jpg").read_bytes() == b"b"
    assert read_json(path / "session.json") == {
        "id": path.name, "started_at": T0 + 0.123, "ended_at": T0 + 4, "peak_motion": 0.5,
        "frames": [{"file": "frame-00.jpg", "ts": T0 + 1, "sharpness": 3.0},
                   {"file": "frame-01.jpg", "ts": T0 + 2, "sharpness": 4.0}],
    }
    assert list((tmp_path / ".tmp").iterdir()) == []


def test_failed_write_leaves_nothing_and_does_not_raise(tmp_path, monkeypatch):
    def full_disk(*_):
        raise OSError(28, "No space left")
    monkeypatch.setattr("fridge_vision.session.write_json", full_disk)
    Capture(Settings(data_dir=tmp_path)).save(Session(T0, T0, 0.5, [Frame(T0, b"a", 1.0)]))
    assert list((tmp_path / "sessions").iterdir()) == []
    assert list((tmp_path / ".tmp").iterdir()) == []


def test_purge_removes_only_expired_sessions(tmp_path):
    day = 86400
    sessions = tmp_path / "sessions"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    old, recent = session_id(T0 - 15 * day), session_id(T0 - 13 * day)
    for name in (old, recent, "family-photos", "20200101", "20209999-000000-000"):
        (sessions / name).mkdir(parents=True)
        (sessions / name / "file").write_text("x")
    (sessions / old / "link").symlink_to(outside)
    (sessions / "20200101-000000-000").symlink_to(outside)
    (sessions / "20200102-000000-000").write_text("a file")
    (tmp_path / ".tmp" / old).mkdir(parents=True)  # crash leftover

    assert purge(tmp_path, 14, T0) == 2
    assert {p.name for p in sessions.iterdir()} == {
        recent, "family-photos", "20200101", "20209999-000000-000",
        "20200101-000000-000", "20200102-000000-000"}
    assert (outside / "keep.txt").exists()
    assert list((tmp_path / ".tmp").iterdir()) == []


def test_purge_ignores_a_linked_sessions_folder(tmp_path):
    (tmp_path / "real" / "20200101-000000-000").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "sessions").symlink_to(tmp_path / "real")
    assert purge(tmp_path / "data", 14, T0) == 0
    assert (tmp_path / "real" / "20200101-000000-000").exists()


# --- loop ---

def test_end_to_end_on_a_local_video(tmp_path):
    fps = 10
    video = tmp_path / "video.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), fps, (640, 360))
    assert writer.isOpened()
    for i in range(14 * fps):
        image = scene()
        if 4 * fps <= i < 7 * fps:  # something crosses the image between 4 s and 7 s
            x = (i - 4 * fps) * 18
            cv2.rectangle(image, (x, 80), (x + 100, 280), (255, 255, 255), -1)
        writer.write(image)
    writer.release()

    data = tmp_path / "data"
    save_roi(data, Roi(0.1, 0.1, 0.8, 0.8))
    ticks = itertools.count()
    service = Capture(Settings(stream_url=str(video), data_dir=data),
                      clock=lambda: T0 + next(ticks) / fps)
    assert service.stream() is True

    [folder] = (data / "sessions").iterdir()
    meta = read_json(folder / "session.json")
    assert meta["started_at"] < T0 + 4.5 and T0 + 6 < meta["ended_at"] < T0 + 10
    assert meta["peak_motion"] > 0.04
    assert len(meta["frames"]) == 8
    for frame in meta["frames"]:
        assert cv2.imread(str(folder / frame["file"])).shape == (360, 640, 3)
    assert cv2.imread(str(data / "latest.jpg")).shape == (360, 640, 3)
    status = read_json(data / "status.json")
    assert status["connected"] is True and status["updated_at"] > T0


def test_retry_delay_grows_and_is_capped(tmp_path, monkeypatch, caplog):
    service = Capture(Settings(data_dir=tmp_path))
    attempts, now = itertools.count(1), [0.0]
    monkeypatch.setattr(capture.time, "monotonic", lambda: now[0])

    def wait(seconds):
        now[0] += seconds
        return False
    monkeypatch.setattr(service.stop, "wait", wait)

    def stream():
        if next(attempts) == 8:
            service.stop.set()
        raise RuntimeError(f"cannot open rtsp://user:{SECRET}@cam/live")
    monkeypatch.setattr(service, "stream", stream)

    service.run()
    delays = [r.args[0] for r in caplog.records if "retrying" in r.msg]
    assert delays == [1, 2, 4, 8, 16, 30, 30]
    assert "RuntimeError" in caplog.text and SECRET not in caplog.text
    assert read_json(tmp_path / "status.json")["connected"] is False


@pytest.fixture
def refusing_rtsp_server():
    """Answers 404 to every request, and records what it was asked."""
    requests = []
    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            with client:
                client.settimeout(2)
                try:
                    while data := client.recv(4096):
                        requests.append(data)
                        cseq = data.split(b"CSeq: ")[1].split(b"\r\n")[0]
                        client.sendall(b"RTSP/1.0 404 Not Found\r\nCSeq: " + cseq + b"\r\n\r\n")
                except (OSError, IndexError):
                    pass
    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()[1], requests
    server.close()


def test_process_hides_url_and_stops_on_sigterm(tmp_path, refusing_rtsp_server):
    port, requests = refusing_rtsp_server
    env = os.environ | {
        "STREAM_URL": f"rtsp://user:{SECRET}@127.0.0.1:{port}/private-path",
        "DATA_DIR": str(tmp_path), "OPENCV_FFMPEG_DEBUG": "1", "OPENCV_FFMPEG_LOGLEVEL": "56"}
    process = subprocess.Popen([sys.executable, "-m", "fridge_vision.capture"], env=env, text=True,
                               cwd=Path(__file__).parent.parent,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 20
        while not (tmp_path / "status.json").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=15)
    finally:
        process.kill()
    assert process.returncode == 0
    assert requests  # FFmpeg really spoke RTSP over TCP
    assert read_json(tmp_path / "status.json")["connected"] is False
    assert "stream unavailable" in output or "stopped" in output
    for private in (SECRET, "private-path", "rtsp://", "127.0.0.1"):
        assert private not in output


def test_purge_keeps_the_newest_sessions_under_the_size_limit(tmp_path):
    names = ["20260101-120000-000", "20260101-130000-000", "20260101-140000-000"]
    for name in names:
        folder = tmp_path / "sessions" / name
        folder.mkdir(parents=True)
        (folder / "frame-00.jpg").write_bytes(b"x" * 100)
    now = datetime(2026, 1, 1, 15, tzinfo=timezone.utc).timestamp()
    assert purge(tmp_path, 14, now, max_bytes=250) == 1
    assert sorted(p.name for p in (tmp_path / "sessions").iterdir()) == names[1:]
