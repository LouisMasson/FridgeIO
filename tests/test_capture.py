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
from fridge_vision.capture import Capture, MotionDetector, RestingReference, crop_gray, sharpness
from fridge_vision.config import Settings
from fridge_vision.session import Frame, Recorder, Session, purge, save_session, select, session_id, thin
from fridge_vision.storage import SESSION_ID, Roi, read_json, save_roi, write_json

T0 = 1_700_000_000.0  # 2023-11-14 22:13:20 UTC
FPS = 8
SECRET = "hunter2"


def feed(recorder, start, seconds, motion, rest=0.0, sharp=lambda i: 10.0):
    """Feed `seconds` of frames at FPS. `motion` and `rest` may be values or t -> value."""
    sessions = []
    count = round(seconds * FPS)
    for i in range(count):
        t = start + i / FPS
        m = motion(t) if callable(motion) else motion
        r = rest(t) if callable(rest) else rest
        session = recorder.add(Frame(t, b"jpeg", sharp(i), m), m, r)
        if session:
            sessions.append(session)
    return sessions, start + count / FPS


def door(recorder, start, open_seconds, closed_seconds):
    """Open then close the door: motion follows, rest mirrors the door state."""
    sessions = []
    t = start
    got, t = feed(recorder, t, closed_seconds, 0.0, rest=1.0)   # calm, door closed
    sessions += got
    got, t = feed(recorder, t, open_seconds, 0.8, rest=0.0)     # door open
    sessions += got
    got, t = feed(recorder, t, closed_seconds, 0.0, rest=1.0)   # door closed again
    sessions += got
    return sessions, t


def scene(width=640, height=360):
    """Textured still image."""
    rng = np.random.default_rng(1)
    small = rng.integers(60, 180, (height // 20, width // 20, 3), dtype=np.uint8)
    return cv2.resize(small, (width, height), interpolation=cv2.INTER_NEAREST)


def scores(images, roi=Roi(), fps=FPS):
    detector = MotionDetector()
    return [detector.score(crop_gray(img, roi), T0 + i / fps) for i, img in enumerate(images)]


# --- state machine ---

def test_triggers_with_preroll_and_closes_when_door_closes():
    recorder = Recorder(Settings())
    _, t = feed(recorder, T0, 10, 0.0, rest=1.0)
    onset = t
    got, t = feed(recorder, t, 2, 0.5, rest=0.0)
    assert got == [] and recorder.recording
    last_motion = t - 1 / FPS
    got, _ = feed(recorder, t, 3, 0.0, rest=1.0)

    [session] = got
    assert not recorder.recording
    assert 4.5 <= onset - session.started_at <= 5.0
    assert session.ended_at == last_motion
    assert session.peak_motion == 0.5
    times = [f.ts for f in session.frames]
    assert times == sorted(times)
    assert 1 <= len(session.frames) <= 16
    assert 1 <= sum(ts < onset for ts in times) <= 4  # pre-roll, without crowding the action


def test_short_or_weak_motion_is_ignored():
    recorder = Recorder(Settings())
    t = T0
    for _ in range(20):
        for seconds, motion in ((0.25, 0.5), (0.5, 0.0), (2, 0.03)):
            sessions, t = feed(recorder, t, seconds, motion)
            assert sessions == [] and not recorder.recording


def test_a_brief_door_close_does_not_split_a_session():
    recorder = Recorder(Settings())
    closed = []
    t = T0
    # open, a brief close too short to confirm (rest < rest_confirm_seconds), open again, close
    for seconds, motion, rest in ((4, 0.0, 1.0), (2, 0.5, 0.0), (0.8, 0.0, 1.0), (2, 0.5, 0.0), (4, 0.0, 1.0)):
        sessions, t = feed(recorder, t, seconds, motion, rest)
        closed += sessions
    assert len(closed) == 1


def test_two_close_passages_become_two_sessions():
    recorder = Recorder(Settings())
    sessions = []
    t = T0
    for seconds, motion, rest in ((4, 0.0, 1.0), (2, 0.8, 0.0), (2, 0.0, 1.0),
                                  (2, 0.8, 0.0), (4, 0.0, 1.0)):
        got, t = feed(recorder, t, seconds, motion, rest)
        sessions += got
    assert len(sessions) == 2


def test_a_long_open_door_stays_one_session():
    recorder = Recorder(Settings())
    sessions, t = door(recorder, T0, open_seconds=20, closed_seconds=4)
    assert len(sessions) == 1
    assert 23 <= sessions[0].ended_at - sessions[0].started_at <= 24  # 4 s before, 20 s open


def test_a_passage_in_front_of_the_fridge_is_discarded():
    recorder = Recorder(Settings())
    sessions = []
    t = T0
    for seconds, motion, rest in ((4, 0.0, 1.0), (3, 0.15, 0.0), (3, 0.0, 1.0)):
        got, t = feed(recorder, t, seconds, motion, rest)
        sessions += got
    assert sessions == []
    assert recorder.discarded == 1


# Sharpness / similarity measured in the kitchen on 2026-12-19 while the fridge was filled, with
# someone standing there all along: (seconds, sharpness, similarity). At rest: about 90 and 0.99.
KITCHEN = [
    (0, 99, .991), (4, 584, .862), (5.1, 1127, .858), (8.3, 946, .858), (13, 959, .811), (17.5, 113, .943),
    (20.5, 130, .965), (24.2, 1078, .861), (27.1, 868, .848), (31.7, 110, .968), (34, 123, .972),
    (38, 843, .837), (41.7, 1067, .843), (47.3, 117, .972), (50.9, 126, .953), (53.8, 1087, .859),
    (58.7, 591, .877), (66.4, 93, .956), (69, 124, .928), (72.5, 649, .883), (76.7, 750, .833),
    (80.3, 43, .876), (81.6, 121, .931), (85.5, 131, .969), (92.5, 1013, .890), (97.3, 1024, .852),
    (99.7, 84, .927), (105.1, 104, .944), (109, 97, .938), (111.4, 374, .838), (119.7, 1775, .845),
]


def test_someone_staying_in_front_of_the_door_does_not_merge_passages():
    """The exact inventory that gave 30 s chunks: seven openings must give seven sessions."""
    s = Settings()
    recorder, sessions = Recorder(s), []
    for i in range(125 * FPS):
        _, sharp, similar = [k for k in KITCHEN if k[0] <= i / FPS][-1]
        rest = 0.0 if sharp > s.open_sharpness_ratio * 90 else similar
        session = recorder.add(Frame(T0 + i / FPS, b"", float(sharp), 0.5), 0.5, rest)
        if session:
            sessions.append(session)
    sessions.append(recorder.finish())
    assert len(sessions) == 7 and all(sessions)
    assert all(len([f for f in x.frames if f.sharpness > 300]) >= 3 for x in sessions)


def test_someone_at_the_closed_door_does_not_start_a_session():
    recorder = Recorder(Settings())
    assert feed(recorder, T0, 20, 0.6, rest=0.94)[0] == [] and not recorder.recording


def test_a_label_shown_before_opening_is_kept():
    recorder = Recorder(Settings())
    _, t = feed(recorder, T0, 10, 0.0, rest=1.0)
    _, opening = feed(recorder, t, 3, 0.4, rest=0.94, sharp=lambda i: 50.0)
    _, t = feed(recorder, opening, 5, 0.8, rest=0.0)
    [session], _ = feed(recorder, t, 3, 0.0, rest=1.0)
    assert sum(opening - 3 <= f.ts < opening for f in session.frames) >= 3


def test_visible_shelves_mean_an_open_door():
    reference = RestingReference(30.0)
    door = np.full((200, 200), 120, np.uint8)
    cv2.line(door, (0, 0), (199, 199), 100, 2)
    person = door.copy()
    person[:, 120:] = 90
    shelves = np.where(np.indices((200, 200)).sum(0) // 3 % 2, 110, 130).astype(np.uint8)
    reference.similarity(door, T0, False)
    assert reference.similarity(person, T0 + 1, True) > Settings().rest_threshold
    assert reference.similarity(shelves, T0 + 2, True) == 0.0  # although its grey level is close


def test_the_closed_door_is_remembered_after_a_short_cut(tmp_path):
    now = [T0]
    service = Capture(Settings(data_dir=tmp_path), clock=lambda: now[0])
    first = service.resting(Roi())
    first.similarity(np.zeros((9, 9), np.uint8), T0, False)
    now[0] += 60
    assert service.resting(Roi()) is first and first.calm_since is None
    assert service.resting(Roi(0, 0, 0.5, 1)) is not first  # another zone
    second = service.reference
    second.similarity(np.zeros((9, 9), np.uint8), now[0], False)
    now[0] += 3600
    assert service.resting(Roi(0, 0, 0.5, 1)) is not second  # the light may have changed


def test_max_duration_is_a_safety_net():
    recorder = Recorder(Settings())
    sessions, _ = feed(recorder, T0, 35, 0.8, rest=0.0)
    [session] = sessions
    assert 29 <= session.ended_at - session.started_at <= 31


def test_memory_stays_bounded():
    recorder = Recorder(Settings())
    most = 0
    for i in range(40 * FPS):
        recorder.add(Frame(T0 + i / FPS, b"", float(i % 7), 0.8), 0.8, 0.0)
        if recorder.recording:
            most = max(most, len(recorder.candidates) + len(recorder.preroll))
    assert most <= 30 * 2 + 1 + 16 // 4  # one image per half second, plus the pre-roll


def test_idle_buffer_is_bounded_by_time():
    recorder = Recorder(Settings(buffer_seconds=5))
    feed(recorder, T0, 60, 0.0)
    assert recorder.buffer[-1].ts - recorder.buffer[0].ts == 5


def test_finish_keeps_an_interrupted_session():
    recorder = Recorder(Settings())
    assert recorder.finish() is None
    feed(recorder, T0, 1, 0.5)
    assert recorder.finish().frames
    assert recorder.finish() is None


def test_thin_keeps_sharp_frames_spread_over_time():
    # One sharp frame per second, surrounded by blurry ones.
    frames = [Frame(T0 + i / FPS, b"", 100.0 if i % FPS == 4 else 1.0) for i in range(8 * FPS)]
    kept = thin(frames, 8)
    assert [f.sharpness for f in kept] == [100.0] * 8
    assert np.allclose(np.diff([f.ts for f in kept]), 1.0)
    assert thin(frames[:3], 8) == frames[:3]


def test_a_product_visible_one_second_gets_two_images():
    recorder = Recorder(Settings())
    _, t = feed(recorder, T0, 5, 0.0, rest=1.0)
    _, t = feed(recorder, t, 2, 0.8)
    shown = t
    _, t = feed(recorder, t, 1, 0.4)
    _, t = feed(recorder, t, 3, 0.8)
    [session], _ = feed(recorder, t, 3, 0.0, rest=1.0)
    assert sum(shown <= f.ts < shown + 1 for f in session.frames) >= 2


def test_long_opening_is_covered_from_start_to_end():
    recorder = Recorder(Settings())
    _, onset = feed(recorder, T0, 5, 0.0, rest=1.0)
    _, calm = feed(recorder, onset, 10, 0.8)
    _, t = feed(recorder, calm, 2, 0.01)  # product held still to show its label
    _, end = feed(recorder, t, 12, 0.8)
    [session], _ = feed(recorder, end, 3, 0.0, rest=1.0)
    times = [f.ts for f in session.frames]
    assert len(times) == 16
    assert times[0] < onset and times[-1] >= end  # scene before and after
    assert any(calm <= ts < calm + 2 for ts in times)
    assert max(np.diff([ts for ts in times if ts >= onset])) <= 4  # it was 14.6 s in the kitchen


def test_select_respects_small_limits():
    frames = [Frame(T0 + i, b"", 1.0, 0.8) for i in range(10)]
    for limit in (1, 2, 3, 16):
        assert 1 <= len(select(frames[:4], frames[4:8], frames[8:], limit, 0.04)) <= limit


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


def test_resting_reference_sees_a_closed_door():
    reference = RestingReference(30.0)
    closed = crop_gray(scene(), Roi())
    open_ = crop_gray(np.clip(scene().astype(int) + 120, 0, 255).astype(np.uint8), Roi())
    t = T0
    for _ in range(8):
        reference.similarity(closed, t, False)
        t += 1 / FPS
    assert reference.similarity(closed, t, False) > 0.97
    assert reference.similarity(closed, t, False) > reference.similarity(open_, t, False)


def test_resting_reference_absorbs_a_light_change():
    reference = RestingReference(calm_seconds=5.0)
    dark = crop_gray(scene(), Roi())
    bright = crop_gray(np.clip(scene().astype(int) + 70, 0, 255).astype(np.uint8), Roi())
    t = T0
    for _ in range(8):
        reference.similarity(dark, t, False)
        t += 1 / FPS
    assert reference.similarity(bright, t, False) < 0.9  # the light changed
    for _ in range(6 * FPS):  # still at the new light level for longer than calm_seconds
        reference.similarity(bright, t, False)
        t += 1 / FPS
    assert reference.similarity(bright, t, False) > 0.97  # the reference caught up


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
    bright = np.clip(scene().astype(int) + 100, 0, 255).astype(np.uint8)
    for i in range(14 * fps):
        writer.write(bright if 4 * fps <= i < 7 * fps else scene())
    writer.release()

    data = tmp_path / "data"
    save_roi(data, Roi(0.1, 0.1, 0.8, 0.8))
    ticks = itertools.count()
    service = Capture(Settings(stream_url=str(video), data_dir=data),
                      clock=lambda: T0 + next(ticks) / fps)
    assert service.stream() is True

    [folder] = (data / "sessions").iterdir()
    meta = read_json(folder / "session.json")
    assert meta["started_at"] < T0 + 4.5 and T0 + 6 < meta["ended_at"] < T0 + 12
    assert meta["peak_motion"] > 0.3
    assert 1 <= len(meta["frames"]) <= 16
    for frame in meta["frames"]:
        assert cv2.imread(str(folder / frame["file"])).shape == (360, 640, 3)
    assert cv2.imread(str(data / "latest.jpg")).shape == (360, 640, 3)
    status = read_json(data / "status.json")
    assert status["connected"] is True and status["updated_at"] > T0


def test_two_quick_openings_on_a_local_video(tmp_path):
    fps = 10
    video = tmp_path / "video.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), fps, (640, 360))
    assert writer.isOpened()
    open_door = np.clip(scene().astype(int) + 100, 0, 255).astype(np.uint8)
    for seconds, image in ((5, scene()), (6, open_door), (3, scene()), (6, open_door), (6, scene())):
        for _ in range(seconds * fps):
            writer.write(image)
    writer.release()

    ticks = itertools.count()
    service = Capture(Settings(stream_url=str(video), data_dir=tmp_path),
                      clock=lambda: T0 + next(ticks) / fps)
    assert service.stream() is True
    assert len(list((tmp_path / "sessions").iterdir())) == 2  # no ghost after each closing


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


def test_pause_stops_reading_and_drops_the_images(tmp_path, monkeypatch):
    service = capture.Capture(Settings(data_dir=tmp_path))
    (tmp_path / "latest.jpg").write_bytes(b"jpeg")
    write_json(tmp_path / "capture.json", {"paused": True})
    read = []

    def wait(seconds):
        assert not (tmp_path / "latest.jpg").exists() and not read
        write_json(tmp_path / "capture.json", {"paused": False})

    def stream():
        read.append(True)
        service.stop.set()
        return True

    monkeypatch.setattr(service.stop, "wait", wait)
    monkeypatch.setattr(service, "stream", stream)
    service.run()
    assert read == [True]


def test_pause_during_an_opening_keeps_nothing(tmp_path, monkeypatch):
    class Camera:
        frames = 0

        def grab(self):
            self.frames += 1
            if self.frames == 40:
                write_json(tmp_path / "capture.json", {"paused": True})
            return self.frames < 400

        def retrieve(self):
            moving = self.frames > 24  # something enters the zone and stays
            return True, np.full((90, 160, 3), 255 if moving else 0, np.uint8)

        def release(self):
            pass

    camera = Camera()
    monkeypatch.setattr(capture.cv2, "VideoCapture", lambda *_: camera)
    service = capture.Capture(Settings(data_dir=tmp_path), clock=lambda: 1000 + camera.frames / 8)
    assert service.stream()
    assert camera.frames < 60
    assert not (tmp_path / "sessions").exists()
