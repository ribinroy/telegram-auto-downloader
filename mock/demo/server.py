#!/usr/bin/env python3
"""
DownLee demo server - the real web app on invented data, for screenshots and the demo video.

    ./venv/bin/python mock/demo/server.py DEMO_DIR [--port 4499]

What it is:
  * the real `WebApp` (every route, the real frontend from frontend/dist), started the way
    backend/main.py starts it - minus Telegram, yt-dlp, the SFTP downloader and every
    background thread that would reach the network;
  * a fresh SQLite database in DEMO_DIR, seeded with an invented library (downloads, sources,
    watched folders, rename rules, speed tests). Nothing touches the real deployment: the
    database, DOWNLOAD_DIR and SCREENSHOTS_DIR are all redirected before backend.config loads;
  * fake outside world at its own boundary: a seedbox (FakeSFTP), two torrent clients, a
    yt-dlp `check_url`, the seedbox usage probe, and the explorer's mount list (only the demo
    folders show, never the host's real disks);
  * a ticker that moves the running downloads forward every second and emits the same
    Socket.IO events the real handlers do, so progress bars, speeds, ETA and the queue are live.

Sign in as  demo / demo-password-1  (no forced password change).
Run make_media.sh MEDIA_DIR first (and pass --media MEDIA_DIR) so the library has real, playable files and thumbnails.
"""
import argparse
import json
import os
import random
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

ap = argparse.ArgumentParser()
ap.add_argument("demo_dir")
ap.add_argument("--port", type=int, default=4499)
ap.add_argument("--fresh", action="store_true", help="drop the demo database first")
ap.add_argument("--media", help="the library folder (DOWNLOAD_DIR); default DEMO_DIR/downloads. It shows in\n"
                "the UI, so a short path (e.g. /tmp/media) reads better in screenshots")
ARGS = ap.parse_args()
DEMO = Path(ARGS.demo_dir).resolve()
DL = Path(ARGS.media).resolve() if ARGS.media else DEMO / "downloads"
BACKUP = DL.parent / "backup"  # a second "disk" for the explorer (beside the library, so its path reads well)

# --- redirect every writable path before backend.config is imported (it mkdirs at import) ---
os.environ.update({
    "DOWNLOAD_DIR": str(DL),
    "SCREENSHOTS_DIR": str(DEMO / "thumbs"),
    "DATABASE_URL": f"sqlite:///{DEMO / 'demo.db'}",
    "JWT_SECRET": "downlee-demo-secret-not-for-production",
    "WEB_PORT": str(ARGS.port),
    "WEB_HOST": "127.0.0.1",
    "SKIP_STARTUP_GREETING": "1",
    "NET_WATCHDOG": "0",
    "TORRENT_WATCH": "0",
    "API_ID": "0",
})
if ARGS.fresh:  # thumbnails are keyed by download id, so they go with the database
    import shutil
    (DEMO / "demo.db").unlink(missing_ok=True)
    shutil.rmtree(DEMO / "thumbs", ignore_errors=True)

import asyncio  # noqa: E402

from backend import database  # noqa: E402
from backend.database import init_database  # noqa: E402

USER, PASSWORD = "demo", "demo-password-1"
NOW = datetime.utcnow()
HOME = "/home/demo"
SEED_HOST = "seedbox.example.net"
GB, MB = 1024 ** 3, 1024 ** 2
rnd = random.Random(7)

# ============================================================================ the library


def ago(**kw):
    return NOW - timedelta(**kw)


VIDEOS = DL / "Videos"
MOVIES = DL / "Movies"
SHOW = "Harbour Lights S01"

# (file, source, author, size, minutes ago, extra)
LIBRARY = [
    ("Aurora Over the Fjords 4K.webm", "youtube.com", "demo", 3.4 * GB, 95, {"url": "https://www.youtube.com/watch?v=aurora4k"}),
    ("The Glass Harbour (2024) 2160p.mkv", "vps", "demo", 20 * GB, 180,
     {"url": f"{HOME}/downloads/complete/The.Glass.Harbour.2024.2160p.UHD.BluRay.x265-ORCA/The Glass Harbour (2024) 2160p.mkv",
      "dest_base": str(MOVIES)}),
    ("Deep Zoom - Mandelbrot Odyssey.webm", "vimeo.com", "demo", 1.2 * GB, 260, {"url": "https://vimeo.com/123456789"}),
    ("Neon Garden - Generative Art.webm", "telegram", "maya:1001", 640 * MB, 400, {}),
    (SHOW, "vps", "autoSync", 7.8 * GB, 560,
     {"url": f"{HOME}/downloads/tv/{SHOW}", "file_count": 8}),
    ("Sunset Drive (Synthwave Mix).webm", "youtube.com", "demo", 820 * MB, 900, {"url": "https://www.youtube.com/watch?v=sunsetdrive"}),
    ("Paper Lanterns (2022) 1080p.mkv", "vps", "demo", 8.5 * GB, 1300,
     {"url": f"{HOME}/downloads/complete/Paper.Lanterns.2022.1080p.BluRay.x264-LUMEN/Paper Lanterns (2022) 1080p.mkv",
      "dest_base": str(MOVIES)}),
    ("Ocean Drift - Ambient Visuals.webm", "telegram", "jonas:1002", 1.6 * GB, 1900, {}),
    ("Cellular Dreams.webm", "vimeo.com", "demo", 410 * MB, 2600, {"url": "https://vimeo.com/987654321"}),
    ("Nebula Flight 360 VR.webm", "telegram", "maya:1001", 5.2 * GB, 3300, {}),
]

# older history without files on disk (analytics, the long tail of the list)
HISTORY_NAMES = [
    ("Harbour.Lights.S01E01.1080p.WEB-DL.DDP5.1.x264-NOVA.mkv", "telegram"),
    ("Harbour.Lights.S01E02.1080p.WEB-DL.DDP5.1.x264-NOVA.mkv", "telegram"),
    ("Kitchen Science - Episode 14.mp4", "youtube.com"),
    ("Lo-fi Beats to Code To (2 Hour Mix).webm", "youtube.com"),
    ("Mountain.Railways.of.the.World.2019.720p.HDTV.x264.mkv", "telegram"),
    ("Conference Talk - Designing Calm Software.mp4", "youtube.com"),
    ("Night Market Street Food Tour.mp4", "vimeo.com"),
    ("Product Launch Keynote.mp4", "x.com"),
    ("Woodworking for Beginners - Part 3.mp4", "youtube.com"),
    ("Starfall.Academy.S02E07.2160p.WEB.H265-COMET.mkv", "vps"),
    ("Starfall.Academy.S02E08.2160p.WEB.H265-COMET.mkv", "vps"),
    ("City Lights Timelapse.mov", "telegram"),
    ("Morning Run Playlist.opus", "soundcloud.com"),
    ("Driftwood.County.S01E03.1080p.AMZN.WEB-DL.x264.mkv", "vps"),
    ("Retro Console Restoration.mp4", "youtube.com"),
    ("Coastal Birds of the North.mkv", "telegram"),
    ("Ambient Rain - 8 Hours.webm", "youtube.com"),
    ("The Quiet Meridian (2025) 1080p.mkv", "vps"),
    ("Holiday Photos 2026.zip", "telegram"),
    ("Linux From Scratch - Talk.mp4", "youtube.com"),
    ("Saltwater.Hymn.2021.1080p.BluRay.DTS.x264.mkv", "vps"),
    ("Cooking With Fire - Episode 2.mp4", "vimeo.com"),
    ("Annual Report.pdf", "telegram"),
    ("Jazz Cafe Live Session.webm", "youtube.com"),
]

# the live part of the list, top of the page first: (file, source, author, total, done fraction,
# speed KB/s - the unit the app stores, status)
ACTIVE = [
    ("Low.Tide.Motel.2020.2160p.WEB-DL.DDP5.1.HDR.H265-TIDE.mkv", "vps", "autoSync", 14.6 * GB, 0.46, 38 * 1024, "downloading"),
    ("Northern Lights Live - 8K Timelapse.webm", "youtube.com", "demo", 2.9 * GB, 0.31, 21 * 1024, "downloading"),
    ("Ridgeline - Full Documentary.mp4", "telegram", "maya:1001", 1.8 * GB, 0.18, 9.5 * 1024, "downloading"),
    ("Fable.and.Fern.S01E05.1080p.WEB.x264-PILOT.mkv", "vps", "demo", 2.3 * GB, 0.0, 0, "waiting"),
    ("Ninth Signal - Behind the Scenes.mp4", "vimeo.com", "demo", 950 * MB, 0.0, 0, "waiting"),
    ("Starfall.Academy.S02E09.2160p.WEB.H265-COMET.mkv", "vps", "autoSync", 6.1 * GB, 0.0, 0, "waiting"),
    ("Midnight Atlas (Director's Cut).mkv", "telegram", "jonas:1002", 11.2 * GB, 0.0, 0, "waiting"),
    ("Cobalt Summer - Soundtrack.flac", "telegram", "maya:1001", 1.1 * GB, 0.37, 0, "stopped"),
]


def seed(db, ytdlp_meta):
    """Fill a fresh demo database."""
    s = db.get_session()
    if s.query(database.Download).count():
        return
    user = db.get_user_by_username("admin")
    if user:
        db.update_user_password(user.id, "admin", PASSWORD)
        s2 = db.get_session()
        u = s2.query(database.User).filter_by(id=user.id).first()
        u.username = USER
        s2.commit()

    def add(file, source, author, total, created, status="done", done=1.0, speed=0.0, **extra):
        d = database.Download(
            message_id=str(uuid.uuid4()) if source != "telegram" else str(rnd.randint(40000, 99999)),
            file=file, status=status, progress=round(done * 100, 1), speed=speed,
            downloaded_bytes=int(total * done), total_bytes=int(total), downloaded_from=source,
            author=author, created_at=created, updated_at=created + timedelta(minutes=rnd.randint(2, 40)),
            pending_time=None,
        )
        for k, v in extra.items():
            setattr(d, k, v)
        s.add(d)
        s.flush()
        return d

    # old history first (spread over 6 weeks, more recent days busier)
    for i in range(140):
        name, src = HISTORY_NAMES[i % len(HISTORY_NAMES)]
        days = rnd.random() ** 1.6 * 42
        created = NOW - timedelta(days=days + 1.5, hours=rnd.randint(0, 23))
        size = rnd.choice([0.3, 0.7, 1.4, 2.2, 4.4, 8.1]) * GB
        author = {"telegram": rnd.choice(["maya:1001", "jonas:1002", "sam:1003"]), "vps": "autoSync"}.get(src, "demo")
        status = "failed" if i % 37 == 5 else "done"
        add(name, src, author, size, created, status=status, done=1.0 if status == "done" else 0.62,
            file_deleted=True, error="Connection reset by peer" if status == "failed" else None)

    # the library with real files
    for file, src, author, total, mins, extra in LIBRARY:
        meta = ytdlp_meta.get(file)
        add(file, src, author, total, ago(minutes=mins), file_meta=json.dumps(meta) if meta else None, **extra)

    # the live part, newest
    for i, (file, src, author, total, done, speed, status) in enumerate(ACTIVE):
        extra = {}
        if src == "vps":
            extra["url"] = f"{HOME}/downloads/complete/{file}"
        add(file, src, author, total, ago(minutes=3 + i), status=status, done=done, speed=speed,
            queue_position=i + 1 if status in ("downloading", "waiting") else None, **extra)
    s.commit()

    # sources, watched folders, rename rules, settings
    db.add_download_type_map("youtube.com", folder=str(VIDEOS), quality="1080p")
    db.add_download_type_map("vimeo.com", folder=str(VIDEOS))
    db.add_download_type_map("telegram", folder=str(VIDEOS))
    db.add_download_type_map("vps", folder=str(DL / "VPS"))
    for path, auto in ((f"{HOME}/downloads/complete", True), (f"{HOME}/downloads/tv", True)):
        f = db.add_vps_watch_folder(path, host=SEED_HOST, port=22, username="demo")
        fid = f["id"] if isinstance(f, dict) else getattr(f, "id", None)
        if fid:
            db.update_vps_watch_folder(fid, auto_sync=auto)
    db.add_rename_rule(r"[._ ](?:2160p|1080p|720p|WEB-DL|WEB|BluRay|UHD|AMZN|HDTV|HDR|DDP5\.1|DTS|x264|x265|H265)\b.*$", "",
                       name="Strip release tags")
    db.add_rename_rule(r"(?<=\w)[._](?=\w)", " ", name="Dots to spaces")
    db.add_rename_rule(r"\b((?:19|20)\d{2})$", r"(\1)", name="Bracket the year")
    from backend.utils import encrypt_secret
    db.set_setting("vps_config", json.dumps({"host": SEED_HOST, "port": 22, "username": "demo",
                                             "password_enc": encrypt_secret("demo"), "remote_path": f"{HOME}/downloads"}))
    db.set_setting("torrent_config", json.dumps({
        "transmission": {"url": f"https://{SEED_HOST}/transmission/rpc", "username": "demo",
                         "password_enc": encrypt_secret("demo"), "download_dir": f"{HOME}/downloads/complete",
                         "incomplete_dir": f"{HOME}/downloads/incomplete", "local_dir": str(MOVIES),
                         "stop_on_complete": True},
        "qbittorrent": {"url": f"https://{SEED_HOST}/qbittorrent", "username": "demo",
                        "password_enc": encrypt_secret("demo"), "download_dir": f"{HOME}/downloads/tv",
                        "incomplete_dir": f"{HOME}/downloads/incomplete", "local_dir": "", "stop_on_complete": True},
        "telegram_default": "transmission",
    }))
    db.set_setting("download_limits", json.dumps({"global": 3, "telegram": None, "ytdlp": None, "vps": 2}))
    for i in range(6):
        db.add_speed_test("browser" if i % 2 else "internet",
                          ping={"min": 3 + i, "avg": 5 + i, "max": 9 + i, "jitter": 1.2},
                          download_mbps=930 - i * 37 if i % 2 == 0 else 610 - i * 20,
                          upload_mbps=480 - i * 11, client="Fibre Co." if i % 2 == 0 else "Mozilla/5.0 (X11; Linux x86_64) Chrome/130",
                          ip="203.0.113.7" if i % 2 == 0 else "192.168.1.20")


# ============================================================================ thumbnails + metadata


def library_media():
    """Probe the generated files and make the list's hover thumbnails (real ffmpeg, same code)."""
    from backend import file_meta as fm
    metas, thumbs = {}, []
    for file, src, *_ in LIBRARY:
        p = MOVIES / file if file.endswith(".mkv") and "(" in file else VIDEOS / file
        if not p.exists():
            continue
        probe = asyncio.run(fm.probe_video(str(p)))
        if probe:
            m = fm.extract_meta(probe)
            # the clips are short procedural loops; the list shows the film they stand in for
            if "2160p" in file or "4K" in file:
                m.setdefault("video", {}).update(width=3840, height=2160, codec="hevc", bit_depth=10)
            if "Lanterns" in file:
                m.setdefault("video", {}).update(width=1920, height=1080, codec="h264")
            m["duration"] = {"The Glass": 7440, "Paper": 6120}.get(file.split(" ")[0] + (" " + file.split(" ")[1] if file.startswith("The") else ""), m.get("duration"))
            metas[file] = m
            thumbs.append((file, p, float(probe.get("format", {}).get("duration") or 10)))
    return metas, thumbs


def make_thumbs(db, thumbs):
    from backend import file_meta as fm
    for file, path, dur in thumbs:
        d = db.get_download(file)
        if d and not d.get("thumb_count"):
            asyncio.run(fm.generate_thumbnails(d["id"], str(path), dur))


# ============================================================================ the fake seedbox


class FakeSFTP:
    """paramiko SFTPClient stand-in over an invented seedbox tree."""

    def __init__(self, tree):
        self.tree = tree

    def normalize(self, path):
        if path in (".", "", "~"):
            return HOME
        return path.rstrip("/") or "/"

    def _attr(self, name, size, mtime):
        import stat as st
        a = type("Attr", (), {})()
        a.filename = name
        a.st_mode = (st.S_IFDIR | 0o755) if size is None else (st.S_IFREG | 0o644)
        a.st_size = 0 if size is None else int(size)
        a.st_mtime = mtime
        a.st_atime = mtime
        a.st_uid = a.st_gid = 1000
        return a

    def listdir_attr(self, path):
        path = self.normalize(path)
        if path not in self.tree:
            raise IOError(2, "No such file")
        return [self._attr(n, s, int((NOW - timedelta(hours=i * 7 + 1)).timestamp()))
                for i, (n, s) in enumerate(self.tree[path].items())]

    def listdir(self, path):
        return [a.filename for a in self.listdir_attr(path)]

    def stat(self, path):
        path = self.normalize(path)
        if path in self.tree:
            return self._attr(path.rsplit("/", 1)[-1], None, int(NOW.timestamp()))
        parent, _, name = path.rpartition("/")
        if name in self.tree.get(parent, {}):
            return self._attr(name, self.tree[parent][name], int(NOW.timestamp()))
        raise IOError(2, "No such file")

    lstat = stat

    def close(self):
        pass


class FakeSSH:
    def close(self):
        pass

    def exec_command(self, *a, **k):
        raise IOError("demo seedbox has no shell")


C = f"{HOME}/downloads/complete"
T = f"{HOME}/downloads/tv"
SEEDBOX = {
    HOME: {"downloads": None},
    f"{HOME}/downloads": {"complete": None, "tv": None, "incomplete": None},
    f"{HOME}/downloads/incomplete": {},
    C: {
        "The.Glass.Harbour.2024.2160p.UHD.BluRay.x265-ORCA": None,
        "Paper.Lanterns.2022.1080p.BluRay.x264-LUMEN": None,
        "Low.Tide.Motel.2020.2160p.WEB-DL.DDP5.1.HDR.H265-TIDE.mkv": 14.6 * GB,
        "Fable.and.Fern.S01E05.1080p.WEB.x264-PILOT.mkv": 2.3 * GB,
        "Starfall.Academy.S02E09.2160p.WEB.H265-COMET.mkv": 6.1 * GB,
        "Open.Source.Film.Festival.Shorts.2026": None,
        "ubuntu-24.04.1-desktop-amd64.iso": 5.7 * GB,
        "Saltwater.Hymn.2021.1080p.BluRay.DTS.x264.mkv": 9.8 * GB,
    },
    f"{C}/The.Glass.Harbour.2024.2160p.UHD.BluRay.x265-ORCA": {"The Glass Harbour (2024) 2160p.mkv": 20 * GB, "sample.mkv": 120 * MB},
    f"{C}/Paper.Lanterns.2022.1080p.BluRay.x264-LUMEN": {"Paper Lanterns (2022) 1080p.mkv": 8.5 * GB},
    f"{C}/Open.Source.Film.Festival.Shorts.2026": {f"Short {i:02d}.mkv": (0.4 + i / 10) * GB for i in range(1, 9)},
    T: {SHOW: None, "Driftwood.County.S01": None, "Starfall.Academy.S02": None},
    f"{T}/{SHOW}": {**{f"Harbour Lights S01E0{i}.mkv": 1.3 * GB for i in range(1, 7)},
                    "Harbour Lights S01E01.en.srt": 48_000, "README.txt": 1_200},
    f"{T}/Driftwood.County.S01": {f"Driftwood.County.S01E0{i}.1080p.mkv": 1.6 * GB for i in range(1, 9)},
    f"{T}/Starfall.Academy.S02": {f"Starfall.Academy.S02E{i:02d}.2160p.mkv": 6.1 * GB for i in range(1, 11)},
}


def fake_open_vps_sftp(*a, **k):
    return FakeSSH(), FakeSFTP(SEEDBOX)


def fake_usage(*a, **k):
    return {
        "host": SEED_HOST,
        "disk": {"used": int(1.42 * 1024 * GB), "limit": 2 * 1024 * GB, "percent": 71.0,
                 "filesystem": "/dev/md3", "source": "quota"},
        "clients": [
            {"client": "transmission", "downloaded": int(8.4 * 1024 * GB), "uploaded": int(11.9 * 1024 * GB), "ratio": 1.42,
             "session_downloaded": 318 * GB, "session_uploaded": 402 * GB, "free_space": int(590 * GB)},
            {"client": "qbittorrent", "downloaded": int(3.1 * 1024 * GB), "uploaded": int(4.6 * 1024 * GB), "ratio": 1.48,
             "session_downloaded": 96 * GB, "session_uploaded": 121 * GB, "free_space": int(590 * GB)},
        ],
        "traffic": {"downloaded": int(11.5 * 1024 * GB), "uploaded": int(16.5 * 1024 * GB)},
        "server": {
            "volume": {"filesystem": "/dev/md3", "mount": "/home", "total": 64 * 1024 * GB, "used": 41 * 1024 * GB,
                       "avail": 23 * 1024 * GB, "percent": 64.0},
            "load": {"load1": 3.2, "load5": 2.9, "load15": 2.6, "cores": 16, "percent": 20.0},
            "net": {"iface": "eth0", "rx_bytes": 9 * 1024 ** 4, "tx_bytes": 13 * 1024 ** 4,
                    "rx_rate": 61 * MB, "tx_rate": 34 * MB, "window": 60},
        },
        "cached_at": time.time(),
    }


# ============================================================================ fake torrent clients


def _t(i, name, status, pct, size, ddir, down=0, up=0, seeds=0, peers=0, added_days=1, force=None):
    left = size * (1 - pct / 100)
    return {
        "id": i, "name": name, "hash": f"{i:02x}" + uuid.uuid5(uuid.NAMESPACE_URL, name).hex[:38],
        "status": status, "percent_done": pct, "rate_download": down, "rate_upload": up,
        "total_size": int(size), "eta": int(left / down) if down else None, "download_dir": ddir,
        "content_path": f"{ddir}/{name}", "error": None, "peers_connected": peers, "seeds_connected": seeds,
        "leeches_connected": max(0, peers - seeds), "seeds_total": seeds * 6 or None, "leeches_total": peers * 3 or None,
        "added_date": int((NOW - timedelta(days=added_days)).timestamp()), "force_start": force,
    }


TORRENTS = {
    "transmission": [
        _t(1, "The.Glass.Harbour.2024.2160p.UHD.BluRay.x265-ORCA", "completed", 100, 20.1 * GB, C, added_days=1),
        _t(2, "Paper.Lanterns.2022.1080p.BluRay.x264-LUMEN", "completed", 100, 8.5 * GB, C, added_days=2),
        _t(3, "Open.Source.Film.Festival.Shorts.2026", "downloading", 63.4, 7.6 * GB, C, down=24 * MB, up=1.2 * MB, seeds=41, peers=58, added_days=0),
        _t(4, "ubuntu-24.04.1-desktop-amd64.iso", "completed", 100, 5.7 * GB, C, added_days=3),
        _t(5, "Saltwater.Hymn.2021.1080p.BluRay.DTS.x264.mkv", "completed", 100, 9.8 * GB, C, added_days=4),
        _t(6, "debian-12.8.0-amd64-DVD-1.iso", "downloading", 41.2, 3.7 * GB, C, down=11 * MB, up=0.4 * MB, seeds=19, peers=27, added_days=0),
        _t(7, "Night.Owl.Radio.Archive.2025.FLAC", "stopped", 22.5, 4.1 * GB, C, added_days=5),
        _t(8, "Blender.Open.Movies.Collection.4K", "download-wait", 0, 31.4 * GB, C, added_days=0),
    ],
    "qbittorrent": [
        _t(11, SHOW, "completed", 100, 7.8 * GB, T, added_days=1),
        _t(12, "Driftwood.County.S01", "downloading", 78.9, 12.8 * GB, T, down=31 * MB, up=2.2 * MB, seeds=64, peers=80, added_days=0, force=True),
        _t(13, "Starfall.Academy.S02", "downloading", 12.3, 61 * GB, T, down=17 * MB, up=0.8 * MB, seeds=22, peers=35, added_days=0, force=False),
        _t(14, "Fedora-Workstation-Live-x86_64-41", "completed", 100, 2.2 * GB, T, added_days=6, force=False),
    ],
}


def fake_list(client):
    out = []
    for t in TORRENTS[client]:
        t = dict(t)
        if t["status"] == "downloading":  # drift so a 20 s refresh shows movement
            k = (time.time() / 60) % 1
            t["percent_done"] = round(min(99.4, t["percent_done"] + k * 4), 1)
            t["rate_download"] = int(t["rate_download"] * (0.85 + 0.3 * rnd.random()))
        out.append(t)
    return out


def fake_details(client, h):
    t = next((x for x in fake_list(client) if x["hash"] == h), None)
    if not t:
        raise ValueError("Torrent not found")
    name = t["name"]
    entries = SEEDBOX.get(f"{t['download_dir']}/{name}") or {name: t["total_size"]}
    extra = {}
    if name == SHOW:
        extra = {"sample.mkv": 90 * MB, "Harbour Lights S01.nfo": 4_000}
    files = []
    for i, (fn, size) in enumerate({**entries, **extra}.items()):
        pct = t["percent_done"] if t["percent_done"] < 100 else 100
        if t["status"] == "downloading":
            pct = min(100, max(0, pct + (i - 3) * 14))
        skip = fn.startswith("sample") or fn.endswith(".nfo")
        prio = "skip" if skip else ("high" if i == 0 else "normal")
        path = f"{name}/{fn}" if f"{t['download_dir']}/{name}" in SEEDBOX or extra else fn
        files.append({"index": i, "path": path, "size": int(size), "downloaded": int(size * pct / 100),
                      "percent_done": round(pct, 1), "wanted": not skip, "priority": prio})
    prios = ["skip", "low", "normal", "high"] if client == "transmission" else ["skip", "normal", "high", "max"]
    return {
        "torrent": t, "files": files, "priorities": prios, "rename_renames_folder": client == "transmission",
        "info": {"ratio": 1.37, "uploaded": int(t["total_size"] * 1.37 * t["percent_done"] / 100),
                 "downloaded": int(t["total_size"] * t["percent_done"] / 100),
                 "added_date": t["added_date"], "done_date": t["added_date"] + 5400 if t["percent_done"] >= 100 else None,
                 "comment": "Invented torrent for the DownLee demo", "private": False,
                 "piece_size": 8 * MB, "piece_count": int(t["total_size"] / (8 * MB)),
                 "trackers": [{"host": "tracker.example.org", "seeds": 412, "leeches": 37, "message": None},
                              {"host": "open.tracker.example.net", "seeds": 96, "leeches": 12, "message": None}]},
    }


def fake_control(client, action, hashes, delete_data=False):
    return {"ok": True}


def fake_priority(client, h, indices, priority):
    return None


# ============================================================================ fake yt-dlp


class FakeYtdlp:
    def check_url(self, url):
        return {
            "supported": True, "title": "Glacier Lagoon - Drone Flight 4K", "duration": 1934,
            "uploader": "Northern Skies Studio", "ext": "webm", "filesize": int(2.9 * GB),
            "best_format_id": "315+251",
            "formats": [
                {"format_id": "571+251", "ext": "webm", "resolution": "7680x4320", "height": 4320, "width": 7680, "filesize": int(9.8 * GB), "has_audio": True, "tbr": 42000, "label": "4320p (8K) · webm"},
                {"format_id": "315+251", "ext": "webm", "resolution": "3840x2160", "height": 2160, "width": 3840, "filesize": int(2.9 * GB), "has_audio": True, "tbr": 18000, "label": "2160p (4K) · webm"},
                {"format_id": "299+140", "ext": "mp4", "resolution": "1920x1080", "height": 1080, "width": 1920, "filesize": int(760 * MB), "has_audio": True, "tbr": 4500, "label": "1080p · mp4"},
                {"format_id": "140", "ext": "m4a", "resolution": "audio only", "height": None, "filesize": int(31 * MB), "has_audio": True, "tbr": 128, "label": "Audio only · m4a"},
            ],
        }

    def start_download(self, url, loop, format_id=None, title=None, ext=None, filesize=None, resolution=None, author=None):
        from backend.download_queue import admit
        db = database.get_db()
        name = f"{title or 'Video'}.{ext or 'webm'}"
        mid = str(uuid.uuid4())

        def create(status, position):  # download_queue.admit's callback: status + place in line
            return db.add_download(name, status=status, progress=0, speed=0, message_id=mid,
                                   downloaded_from="youtube.com", url=url, total_bytes=int(filesize or 2 * GB),
                                   author=author, format_id=format_id, queue_position=position)
        _, started = admit("ytdlp", create)
        WEB.socketio.emit("download:new", db.get_download_by_message_id(mid))
        WEB.emit_stats()
        return {"message_id": mid, "status": "downloading" if started else "waiting", "file": name}


# ============================================================================ live progress


def ticker():
    """Advance running downloads every second, finish them, promote the waiting line."""
    db = database.get_db()
    base_speed = {}
    while True:
        time.sleep(1.0)
        try:
            s = db.get_session()
            rows = s.query(database.Download).filter(database.Download.status == "downloading",
                                                     database.Download.deleted_at.is_(None)).all()
            for d in rows:
                total = d.total_bytes or 2 * GB
                sp = base_speed.setdefault(d.message_id, d.speed or rnd.choice([14, 19, 27, 33]) * 1024)  # KB/s
                speed = sp * (0.82 + 0.36 * rnd.random())
                got = min(total, (d.downloaded_bytes or 0) + speed * 1024)
                d.downloaded_bytes, d.speed = int(got), speed
                d.progress = round(got * 100 / total, 1)
                d.pending_time = (total - got) / (speed * 1024) if speed else None
                if got >= total:
                    d.status, d.speed, d.progress, d.queue_position = "done", 0, 100, None
                d.updated_at = datetime.utcnow()
            s.commit()
            for d in rows:
                WEB.socketio.emit("download:progress", {
                    "message_id": d.message_id, "progress": d.progress, "downloaded_bytes": d.downloaded_bytes,
                    "total_bytes": d.total_bytes, "speed": d.speed, "pending_time": d.pending_time})
                if d.status == "done":
                    WEB.emit_status(d.message_id, "done")
            # keep the global limit full from the waiting line
            limit = 3
            running = s.query(database.Download).filter(database.Download.status == "downloading").count()
            if running < limit:
                nxt = (s.query(database.Download).filter(database.Download.status == "waiting")
                       .order_by(database.Download.queue_position).first())
                if nxt:
                    nxt.status = "downloading"
                    s.commit()
                    WEB.emit_status(nxt.message_id, "downloading")
                    WEB.socketio.emit("queue:changed")
            WEB.emit_stats()
        except Exception as e:  # noqa: BLE001 - a demo ticker must never die
            print("ticker:", e, file=sys.stderr)


# ============================================================================ wiring


def replace_view(app, rule, method, fn):
    for r in app.url_map.iter_rules():
        if r.rule == rule and method in r.methods:
            app.view_functions[r.endpoint] = fn
            return
    raise KeyError(rule)


def main():
    global WEB
    db = init_database(os.environ["DATABASE_URL"])
    metas, thumbs = library_media()
    seed(db, metas)

    # the outside world, faked at its boundary
    import backend.files as fs
    import backend.remote_files as rfs
    import backend.web_app.routes.torrent as rt
    import backend.web_app.routes.vps_browse as rv
    import backend.web_app.vps as wv
    for mod in (rv, wv):
        mod.open_vps_sftp = fake_open_vps_sftp
    rv.vps_usage_snapshot = fake_usage
    rt.torrent_list, rt.torrent_details = fake_list, fake_details
    rt.torrent_control, rt.torrent_set_file_priority = fake_control, fake_priority
    rt.torrent_test = lambda *a, **k: {"success": True, "message": "Connected (demo)"}
    rfs.list_roots = lambda *a, **k: []
    fs.list_roots = lambda: [r for r in (
        fs.describe_root(str(DL), "Media", "disk", "drive"),
        fs.describe_root(str(BACKUP), "Backup", "disk", "drive"),
        fs.describe_root(str(DL), "Downloads", "folder", "folder"),
    ) if r]
    (BACKUP / "Photos 2026").mkdir(parents=True, exist_ok=True)

    from backend.web_app import WebApp
    WEB = WebApp(download_tasks={}, ytdlp_downloader=FakeYtdlp(), event_loop=asyncio.new_event_loop(),
                 telegram_downloader=None, vps_downloader=None)
    from flask import jsonify
    replace_view(WEB.app, "/api/vps/usage", "GET", lambda: jsonify(fake_usage()))

    # the handlers that would do the work are not wired, so their buttons are faked at the route:
    # the same status changes and events, with the ticker doing the "downloading"
    from flask import request

    def fake_stop_one(message_id, requeue=False):
        message_id = str(message_id or "")
        if not db.get_download_by_message_id(message_id):
            return "Download not found"
        status = "waiting" if requeue else "stopped"
        db.update_download_by_message_id(message_id, status=status, speed=0, pending_time=None)
        WEB.emit_status(message_id, status)
        return None

    WEB.stop_one_download = fake_stop_one

    def fake_resume():
        mid = str((request.json or {}).get("message_id") or "")
        from backend.download_queue import admit_existing
        d = db.get_download_by_message_id(mid)
        if not d:
            return jsonify({"error": "Download not found"}), 404
        if admit_existing(d) == "queued":
            return jsonify({"status": "waiting"})
        db.update_download_by_message_id(mid, status="downloading", error=None)
        WEB.emit_status(mid, "downloading")
        return jsonify({"status": "downloading"})

    def fake_vps_download():
        data = request.json or {}
        path = (data.get("path") or "").strip()
        name = path.rstrip("/").rsplit("/", 1)[-1]
        size = int(data.get("size") or 0) or int(rnd.choice([2.1, 4.4, 7.8]) * GB)
        mid = str(uuid.uuid4())
        from backend.download_queue import admit

        def create(status, position):
            return db.add_download(name, status=status, message_id=mid, downloaded_from="vps", url=path,
                                   total_bytes=size, author=USER, queue_position=position)
        _, started = admit("vps", create)
        WEB.socketio.emit("download:new", db.get_download_by_message_id(mid))
        WEB.emit_stats()
        return jsonify({"message_id": mid, "status": "downloading" if started else "waiting", "file": name})

    replace_view(WEB.app, "/api/resume", "POST", fake_resume)
    replace_view(WEB.app, "/api/vps/download", "POST", fake_vps_download)

    @WEB.app.route("/demo/reset", methods=["POST"])
    def demo_reset():  # put the live part of the list back where it started (between takes)
        s = db.get_session()
        for i, (file, src, author, total, done, speed, status) in enumerate(ACTIVE):
            d = s.query(database.Download).filter_by(file=file).first()
            if d:
                d.status, d.downloaded_bytes, d.progress, d.speed = status, int(total * done), round(done * 100, 1), speed
                d.queue_position, d.deleted_at = (i + 1 if status in ("downloading", "waiting") else None), None
        seeded = {x[0] for x in LIBRARY} | {x[0] for x in ACTIVE} | {x[0] for x in HISTORY_NAMES}
        for d in s.query(database.Download).filter(database.Download.file.notin_(seeded)).all():
            s.delete(d)  # anything a take started (a URL download, a VPS pull), even before a restart
        for d in s.query(database.Download).filter(database.Download.file.like("Glacier Lagoon%"),
                                                   ).all():
            s.delete(d)
        s.commit()
        import shutil
        for child in (BACKUP).iterdir():  # whatever a take pasted into the Backup drive
            if child.name != "Photos 2026":
                shutil.rmtree(child) if child.is_dir() else child.unlink()
        return jsonify({"ok": True})

    threading.Thread(target=lambda: make_thumbs(db, thumbs), daemon=True).start()
    threading.Thread(target=ticker, daemon=True).start()
    print(f"DownLee demo on http://127.0.0.1:{ARGS.port}  (sign in: {USER} / {PASSWORD})")
    WEB.run()


if __name__ == "__main__":
    main()
