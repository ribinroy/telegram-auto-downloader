"""Torrent-client helpers.

Two clients are supported side-by-side: Transmission (JSON-RPC) and qBittorrent
(WebUI API v2, in qbittorrent.py). Config lives in the `torrent_config` setting
as a nested document keyed by client, with a `telegram_default` pointer for
unattended Telegram-channel magnets. The `torrent_*` dispatchers take an explicit
client and route to the right backend; everything keys torrents by hash so one
code path drives both."""
import json
import posixpath
import urllib.parse
from backend.database import get_db

CLIENTS = ("transmission", "qbittorrent")

# Telegram-sourced magnets are routed to dedicated subfolders (in-progress data
# temps through 'progress').
TELEGRAM_TORRENT_SUBDIR = "telegram/downloads"
TELEGRAM_PROGRESS_SUBDIR = "telegram/progress"

# Transmission status codes -> shared status labels.
_TRANSMISSION_STATUS = {
    0: "stopped", 1: "check-wait", 2: "checking",
    3: "download-wait", 4: "downloading", 5: "seed-wait", 6: "seeding",
}


def normalize_transmission_url(url: str) -> str:
    """Normalize a Transmission web/RPC URL to the RPC endpoint.

    Accepts the web UI URL (.../transmission/web/), a bare host:port, or the
    RPC URL itself, and returns the .../transmission/rpc endpoint."""
    url = (url or "").strip().rstrip("/")
    if url.endswith("/web"):
        return url[:-4] + "/rpc"
    if url.endswith("/rpc"):
        return url
    return url + ("/rpc" if "/transmission" in url else "/transmission/rpc")


# ---------------------------------------------------------------------------
# Config storage (nested, per-client)
# ---------------------------------------------------------------------------

def read_torrent_settings() -> dict:
    """Return the raw nested torrent config (sub-configs keep `password_enc`).

    Migrates the legacy flat Transmission shape (top-level `url`) into
    {transmission: <old>, telegram_default: 'transmission'}."""
    raw = get_db().get_setting("torrent_config")
    if not raw:
        return {"transmission": {}, "qbittorrent": {}, "telegram_default": None}
    try:
        cfg = json.loads(raw)
    except Exception:
        return {"transmission": {}, "qbittorrent": {}, "telegram_default": None}
    if "url" in cfg and "transmission" not in cfg and "qbittorrent" not in cfg:
        # Legacy flat Transmission config.
        return {
            "transmission": {
                "url": cfg.get("url", ""),
                "username": cfg.get("username", ""),
                "password_enc": cfg.get("password_enc", ""),
                "download_dir": cfg.get("download_dir", ""),
                "incomplete_dir": cfg.get("incomplete_dir", ""),
            },
            "qbittorrent": {},
            "telegram_default": "transmission" if cfg.get("url") else None,
        }
    cfg.setdefault("transmission", {})
    cfg.setdefault("qbittorrent", {})
    cfg.setdefault("telegram_default", None)
    return cfg


def write_torrent_settings(settings: dict):
    get_db().set_setting("torrent_config", json.dumps(settings))


def get_telegram_default():
    """The client string ('transmission'|'qbittorrent') used for Telegram-channel
    magnets, or None if unset/not configured."""
    settings = read_torrent_settings()
    client = settings.get("telegram_default")
    if client in CLIENTS and (settings.get(client) or {}).get("url"):
        return client
    return None


def stop_on_complete_enabled(sub: dict) -> bool:
    """Whether a client's finished torrents should be stopped from seeding.

    Defaults to on: a home setup has already pulled the files down, and the
    upload is just spending the VPS's bandwidth. Private trackers need the
    opposite, which is what the per-client toggle is for."""
    return bool((sub or {}).get("stop_on_complete", True))


def auto_pull_enabled(sub: dict) -> bool:
    """Whether a client's finished torrents are pulled to DownLee on their own.

    Defaults to off: it starts transfers to the home server unasked, so it is
    something a user opts into, not something a config save turns on."""
    return bool((sub or {}).get("auto_pull", False))


def auto_pull_since(sub: dict):
    """Unix time auto-pull was switched on, or None. Only torrents that finish
    after it are pulled - switching it on must not pull the client's whole
    back catalogue."""
    since = (sub or {}).get("auto_pull_since")
    return since if isinstance(since, (int, float)) and since > 0 else None


def load_torrent_config(client):
    """Load a client's config with the password decrypted, plus a `client` key.
    Returns None when that client is not configured."""
    from backend.utils import decrypt_secret
    if client not in CLIENTS:
        return None
    sub = read_torrent_settings().get(client) or {}
    if not sub.get("url"):
        return None
    return {
        "client": client,
        "url": sub["url"],
        "username": sub.get("username", ""),
        "password": decrypt_secret(sub.get("password_enc", "")),
        "download_dir": sub.get("download_dir", ""),
        "incomplete_dir": sub.get("incomplete_dir", ""),
        "local_dir": sub.get("local_dir", ""),
        "stop_on_complete": stop_on_complete_enabled(sub),
    }


# ---------------------------------------------------------------------------
# Transmission backend
# ---------------------------------------------------------------------------

def transmission_rpc(method: str, arguments: dict = None, config: dict = None, timeout: int = 20):
    """Call the Transmission RPC API. Handles the 409 session-id handshake.
    Returns the response 'arguments' dict; raises ValueError with a readable
    message."""
    import base64
    import urllib.request
    import urllib.error

    cfg = config or load_torrent_config("transmission")
    if not cfg:
        raise ValueError("Torrent client is not configured")
    payload = json.dumps({"method": method, "arguments": arguments or {}}).encode()
    headers = {"Content-Type": "application/json"}
    if cfg.get("username") or cfg.get("password"):
        token = base64.b64encode(f"{cfg.get('username', '')}:{cfg.get('password', '')}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"

    session_id = None
    for attempt in range(2):
        req_headers = dict(headers)
        if session_id:
            req_headers["X-Transmission-Session-Id"] = session_id
        req = urllib.request.Request(cfg["url"], data=payload, headers=req_headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 409 and attempt == 0:
                session_id = e.headers.get("X-Transmission-Session-Id")
                continue
            if e.code == 401:
                raise ValueError("Transmission authentication failed — check username/password")
            raise ValueError(f"Transmission returned HTTP {e.code}")
        except urllib.error.URLError as e:
            raise ValueError(f"Cannot reach Transmission: {getattr(e, 'reason', e)}")
        if body.get("result") != "success":
            raise ValueError(f"Transmission error: {body.get('result')}")
        return body.get("arguments", {})
    raise ValueError("Transmission session negotiation failed")


def transmission_apply_session(cfg):
    """Push the incomplete (temp) download directory to Transmission. While a
    torrent downloads its data lives in `incomplete-dir`, then Transmission moves
    it to the torrent's `download-dir` on completion."""
    incomplete = (cfg.get("incomplete_dir") or "").strip()
    args = {"incomplete-dir-enabled": bool(incomplete)}
    if incomplete:
        args["incomplete-dir"] = incomplete
    transmission_rpc("session-set", args, config=cfg)


def transmission_test(cfg):
    session = transmission_rpc("session-get", config=cfg)
    return f"Connected to Transmission {session.get('version', 'unknown version')}"


def transmission_add_magnet(magnet, download_dir=None, incomplete_dir=None, paused=False, config=None):
    """Add a magnet to Transmission. Applies the temp dir right before the add
    (Transmission's incomplete-dir is session-wide but only affects active
    torrents). Returns the raw torrent-add result."""
    cfg = config or load_torrent_config("transmission")
    if not cfg:
        raise ValueError("Torrent client is not configured")
    temp = incomplete_dir if incomplete_dir is not None else cfg.get("incomplete_dir")
    if temp:
        transmission_apply_session({**cfg, "incomplete_dir": temp})
    args = {"filename": magnet}
    if download_dir:
        args["download-dir"] = download_dir
    if paused:
        args["paused"] = True
    return transmission_rpc("torrent-add", args, config=cfg)


def transmission_add_file(torrent_bytes, download_dir=None, incomplete_dir=None, paused=False, config=None):
    """Add a .torrent file to Transmission via base64 metainfo. Returns the raw
    torrent-add result."""
    import base64
    cfg = config or load_torrent_config("transmission")
    if not cfg:
        raise ValueError("Torrent client is not configured")
    temp = incomplete_dir if incomplete_dir is not None else cfg.get("incomplete_dir")
    if temp:
        transmission_apply_session({**cfg, "incomplete_dir": temp})
    args = {"metainfo": base64.b64encode(torrent_bytes).decode()}
    if download_dir:
        args["download-dir"] = download_dir
    if paused:
        args["paused"] = True
    return transmission_rpc("torrent-add", args, config=cfg)


def _transmission_normalize(t):
    """Map a Transmission torrent dict to the shared status shape."""
    def tracker_max(stats, key):
        vals = [s.get(key) for s in (stats or []) if isinstance(s.get(key), int) and s.get(key) >= 0]
        return max(vals) if vals else None

    eta = t.get("eta")
    stats = t.get("trackerStats") or []
    percent = round((t.get("percentDone") or 0) * 100, 1)
    status = _TRANSMISSION_STATUS.get(t.get("status"), "unknown")
    # Transmission reports one "stopped" for both "you paused a half-finished
    # download" and "it finished and is no longer seeding" - and with the
    # torrent watcher stopping seeds on completion, the second is the common
    # case. Calling that "Paused" reads like something went wrong.
    if status == "stopped" and percent >= 100:
        status = "completed"
    return {
        "id": t.get("id"),
        "name": t.get("name"),
        "hash": t.get("hashString"),
        "status": status,
        "percent_done": percent,
        "rate_download": t.get("rateDownload") or 0,
        "rate_upload": t.get("rateUpload") or 0,
        "total_size": t.get("totalSize") or 0,
        "eta": eta if isinstance(eta, int) and eta >= 0 else None,
        "download_dir": t.get("downloadDir"),
        # In Transmission the name *is* the top-level path (renaming it renames
        # the folder), so this is exact - unlike qBittorrent, which reports it.
        "content_path": posixpath.join(t["downloadDir"].rstrip("/"), t["name"])
        if t.get("downloadDir") and t.get("name") else None,
        "error": t.get("errorString") or None,
        "added_date": t.get("addedDate") or 0,
        # When it finished downloading (0 = not yet, or unknown) - what
        # auto-pull compares against the moment it was switched on.
        "done_date": t.get("doneDate") or 0,
        "peers_connected": t.get("peersConnected") or 0,
        "seeds_connected": t.get("peersSendingToUs") or 0,
        "leeches_connected": t.get("peersGettingFromUs") or 0,
        # Transmission has no persistent "forced" flag - torrent-start-now
        # jumps the queue once and nothing records it - so this stays unknown
        # rather than claiming a torrent is not forced when we cannot tell.
        "force_start": None,
        "seeds_total": tracker_max(stats, "seederCount"),
        "leeches_total": tracker_max(stats, "leecherCount"),
    }


def transmission_list(cfg):
    fields = [
        "id", "name", "hashString", "status", "percentDone",
        "rateDownload", "rateUpload", "totalSize", "eta",
        "downloadDir", "errorString", "addedDate", "doneDate",
        "peersConnected", "peersSendingToUs", "peersGettingFromUs",
        "trackerStats",
    ]
    result = transmission_rpc("torrent-get", {"fields": fields}, config=cfg)
    return [_transmission_normalize(t) for t in result.get("torrents", [])]


def transmission_get(cfg, torrent_hash):
    res = transmission_rpc("torrent-get", {
        "ids": [torrent_hash],
        "fields": ["id", "hashString", "name", "percentDone", "rateDownload",
                   "eta", "status", "totalSize", "errorString", "downloadDir"],
    }, config=cfg)
    torrents = res.get("torrents", [])
    return _transmission_normalize(torrents[0]) if torrents else None


def tracker_host(url):
    """'udp://tracker.example.org:1337/announce' -> 'tracker.example.org'."""
    try:
        return urllib.parse.urlparse(url or '').hostname or url
    except ValueError:
        return url


def _positive(value):
    """Clients mark "unknown" with -1 (counts, ratio, dates); report None."""
    return value if isinstance(value, (int, float)) and value >= 0 else None


# Transmission file priority: -1 low, 0 normal, 1 high. An unwanted file is
# reported as 'skip', which is what qBittorrent's priority 0 means as well.
_TRANSMISSION_PRIORITY = {-1: 'low', 0: 'normal', 1: 'high'}
# The levels each client can set on a file, lowest first. They don't line up:
# Transmission has a "low", qBittorrent a "max" above high.
FILE_PRIORITIES = {
    "transmission": ["skip", "low", "normal", "high"],
    "qbittorrent": ["skip", "normal", "high", "max"],
}


def clean_torrent_name(name):
    """A new name for a torrent, file or folder: one path component. Raises
    ValueError otherwise - a '/' would move the file, '..' would climb out."""
    name = (name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("Invalid name")
    return name


def transmission_rename(cfg, torrent_hash, path, new_name):
    """Rename a file, a folder or (path=None) the torrent itself. In
    Transmission the torrent's name *is* its top-level path, so renaming the
    torrent renames that folder/file on disk - there is no separate label."""
    if path is None:
        t = transmission_get(cfg, torrent_hash)
        if not t:
            raise ValueError("That torrent is no longer in the client")
        path = t["name"]
    transmission_rpc("torrent-rename-path", {"ids": [torrent_hash], "path": path, "name": new_name}, config=cfg)


def transmission_set_file_priority(cfg, torrent_hash, indices, priority):
    """Skip files, or download them at a priority. A skipped file that is set
    to a priority again is wanted again - one call does both."""
    args = {"ids": [torrent_hash]}
    if priority == "skip":
        args["files-unwanted"] = indices
    else:
        args["files-wanted"] = indices
        args[f"priority-{priority}"] = indices
    transmission_rpc("torrent-set", args, config=cfg)


def transmission_details(cfg, torrent_hash):
    """One torrent in depth - files, transfer totals, trackers - in the
    shared shape (see torrent_details), or None if the client doesn't know it."""
    fields = [
        "id", "name", "hashString", "status", "percentDone",
        "rateDownload", "rateUpload", "totalSize", "eta",
        "downloadDir", "errorString", "addedDate",
        "peersConnected", "peersSendingToUs", "peersGettingFromUs", "trackerStats",
        "files", "fileStats", "uploadedEver", "downloadedEver", "uploadRatio",
        "doneDate", "comment", "isPrivate", "pieceSize", "pieceCount",
    ]
    res = transmission_rpc("torrent-get", {"ids": [torrent_hash], "fields": fields}, config=cfg)
    torrents = res.get("torrents", [])
    if not torrents:
        return None
    t = torrents[0]
    stats = t.get("fileStats") or []
    files = []
    for index, f in enumerate(t.get("files") or []):
        st = stats[index] if index < len(stats) else {}
        size = f.get("length") or 0
        done = f.get("bytesCompleted") or 0
        wanted = st.get("wanted", True)
        files.append({
            "index": index,
            "path": f.get("name"),
            "size": size,
            "downloaded": done,
            "percent_done": round(done / size * 100, 1) if size else 100.0,
            "wanted": bool(wanted),
            "priority": _TRANSMISSION_PRIORITY.get(st.get("priority"), "normal") if wanted else "skip",
        })
    return {
        "torrent": _transmission_normalize(t),
        "files": files,
        "priorities": FILE_PRIORITIES["transmission"],
        "rename_renames_folder": TORRENT_RENAME_RENAMES_FOLDER["transmission"],
        "info": {
            "ratio": _positive(t.get("uploadRatio")),
            "uploaded": t.get("uploadedEver") or 0,
            "downloaded": t.get("downloadedEver") or 0,
            "added_date": t.get("addedDate") or None,
            "done_date": t.get("doneDate") or None,
            "comment": t.get("comment") or None,
            "private": bool(t.get("isPrivate")),
            "piece_size": t.get("pieceSize") or None,
            "piece_count": t.get("pieceCount") or None,
            "trackers": [{
                "host": tracker_host(s.get("announce")),
                "seeds": _positive(s.get("seederCount")),
                "leeches": _positive(s.get("leecherCount")),
                "message": s.get("lastAnnounceResult") or None,
            } for s in (t.get("trackerStats") or [])],
        },
    }


def transmission_control(cfg, action, hashes, delete_data=False):
    if action == "verify":
        # Recheck local data, then start — recovers a torrent whose files
        # Transmission reports as missing ("No data found").
        transmission_rpc("torrent-verify", {"ids": hashes}, config=cfg)
        transmission_rpc("torrent-start", {"ids": hashes}, config=cfg)
        return
    # torrent-start-now jumps the download queue; plain torrent-start just
    # queues it, which on a busy seedbox can mean nothing visibly happens.
    method = {"start": "torrent-start", "force-start": "torrent-start-now",
              "stop": "torrent-stop", "remove": "torrent-remove"}[action]
    args = {"ids": hashes}  # Transmission accepts hash strings as ids
    if action == "remove" and delete_data:
        args["delete-local-data"] = True
    transmission_rpc(method, args, config=cfg)


def transmission_stats(cfg):
    """Global transfer counters in the shared stats shape."""
    res = transmission_rpc("session-stats", {}, config=cfg)
    cum = res.get("cumulative-stats") or {}
    cur = res.get("current-stats") or {}
    down = cum.get("downloadedBytes") or 0
    up = cum.get("uploadedBytes") or 0
    return {
        "downloaded": down,
        "uploaded": up,
        "session_downloaded": cur.get("downloadedBytes") or 0,
        "session_uploaded": cur.get("uploadedBytes") or 0,
        "ratio": round(up / down, 2) if down else None,
        "free_space": None,
    }


def transmission_set_location(cfg, hashes, location):
    transmission_rpc("torrent-set-location",
                     {"ids": hashes, "location": location, "move": True}, config=cfg)


# Back-compat: a single-hash fetch returning the RAW Transmission dict.
def transmission_get_torrent(torrent_hash, config=None):
    res = transmission_rpc("torrent-get", {
        "ids": [torrent_hash],
        "fields": ["hashString", "name", "percentDone", "rateDownload",
                   "eta", "status", "totalSize", "errorString", "downloadDir"],
    }, config=config)
    torrents = res.get("torrents", [])
    return torrents[0] if torrents else None


# ---------------------------------------------------------------------------
# Client-agnostic dispatchers
# ---------------------------------------------------------------------------

def _resolve(client, config):
    cfg = config or load_torrent_config(client)
    if not cfg:
        raise ValueError(f"{client or 'Torrent'} client is not configured")
    return cfg


def apply_torrent_session(cfg):
    """Push the temp/incomplete dir to whichever client `cfg` describes."""
    if cfg.get("client") == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_apply_session
        qbit_apply_session(cfg)
    else:
        transmission_apply_session(cfg)


def torrent_test(client, config=None):
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_test
        return qbit_test(cfg)
    return transmission_test(cfg)


def torrent_list(client, config=None):
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_list
        return qbit_list(cfg)
    return transmission_list(cfg)


def torrent_get(client, torrent_hash, config=None):
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_get
        return qbit_get(cfg, torrent_hash)
    return transmission_get(cfg, torrent_hash)


def torrent_details(client, torrent_hash, config=None):
    """{torrent, files, info} for one torrent, or None if the client doesn't
    have it. The same shape from both clients:

    - torrent: the normalized status row (as torrent_list)
    - files: [{index, path, size, downloaded, percent_done, wanted,
      priority: skip|low|normal|high|max}] - `path` includes the torrent's
      own top folder, as both clients report it
    - info: {ratio, uploaded, downloaded, added_date, done_date (unix s or
      None), comment, private, piece_size, piece_count,
      trackers: [{host, seeds, leeches, message}]}
    """
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_details
        return qbit_details(cfg, torrent_hash)
    return transmission_details(cfg, torrent_hash)


# What renaming the torrent itself does, per client - the UI says so up front
TORRENT_RENAME_RENAMES_FOLDER = {"transmission": True, "qbittorrent": False}


def torrent_rename(client, torrent_hash, new_name, path=None, config=None):
    """Rename one file (`path` = its full path as details report it) or, with
    no path, the torrent. File renames change the file on the VPS in both
    clients; a torrent rename does in Transmission (its name is its top
    folder) but is only the display name in qBittorrent."""
    new_name = clean_torrent_name(new_name)
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_rename
        return qbit_rename(cfg, torrent_hash, path, new_name)
    return transmission_rename(cfg, torrent_hash, path, new_name)


def torrent_set_file_priority(client, torrent_hash, indices, priority, config=None):
    """Set `priority` (one of FILE_PRIORITIES[client]; 'skip' = don't
    download) on the torrent's files at `indices`. Raises ValueError on a
    level the client doesn't have."""
    if priority not in FILE_PRIORITIES.get(client, []):
        raise ValueError(f"{client} has no file priority '{priority}'")
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_set_file_priority
        return qbit_set_file_priority(cfg, torrent_hash, indices, priority)
    return transmission_set_file_priority(cfg, torrent_hash, indices, priority)


def torrent_stats(client, config=None):
    """Global up/down counters for a client: {downloaded, uploaded, ratio,
    session_downloaded, session_uploaded, free_space}."""
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_stats
        return qbit_stats(cfg)
    return transmission_stats(cfg)


def torrent_control(client, action, hashes, delete_data=False, config=None):
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_control
        return qbit_control(cfg, action, hashes, delete_data)
    return transmission_control(cfg, action, hashes, delete_data)


def torrent_set_location(client, hashes, location, config=None):
    cfg = _resolve(client, config)
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_set_location
        return qbit_set_location(cfg, hashes, location)
    return transmission_set_location(cfg, hashes, location)


def torrent_add_magnet(client, magnet, download_dir=None, incomplete_dir=None, paused=False, config=None):
    """Add a magnet to `client`. When `download_dir` is None, falls back to the
    client's configured default download folder. Returns the normalized
    {name, hash, duplicate}."""
    cfg = _resolve(client, config)
    target_dir = download_dir or cfg.get("download_dir") or None
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_add_magnet
        return qbit_add_magnet(cfg, magnet, download_dir=target_dir,
                               incomplete_dir=incomplete_dir, paused=paused)
    res = transmission_add_magnet(magnet, download_dir=target_dir,
                                  incomplete_dir=incomplete_dir, paused=paused, config=cfg)
    t = res.get("torrent-added") or res.get("torrent-duplicate") or {}
    return {
        "name": t.get("name"),
        "hash": t.get("hashString"),
        "duplicate": "torrent-duplicate" in res,
    }


def torrent_add_file(client, torrent_bytes, download_dir=None, incomplete_dir=None, paused=False, config=None):
    """Add a .torrent file to `client`. Falls back to the client's configured
    default download folder when none is given. Returns {name, hash, duplicate}."""
    cfg = _resolve(client, config)
    target_dir = download_dir or cfg.get("download_dir") or None
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_add_file
        return qbit_add_file(cfg, torrent_bytes, download_dir=target_dir,
                             incomplete_dir=incomplete_dir, paused=paused)
    res = transmission_add_file(torrent_bytes, download_dir=target_dir,
                                incomplete_dir=incomplete_dir, paused=paused, config=cfg)
    t = res.get("torrent-added") or res.get("torrent-duplicate") or {}
    return {
        "name": t.get("name"),
        "hash": t.get("hashString"),
        "duplicate": "torrent-duplicate" in res,
    }


def torrent_telegram_dirs(client, config=None):
    """Resolve (download_dir, progress_dir) for Telegram-sourced magnets for the
    given client. Uses the client's configured default download folder when set;
    otherwise falls back to a `telegram/...` pair beside the client's own default
    download dir (the parent of it)."""
    cfg = _resolve(client, config)
    base = (cfg.get("download_dir") or "").rstrip("/")
    if base:
        prog_base = (cfg.get("incomplete_dir") or base).rstrip("/")
        return (posixpath.join(base, TELEGRAM_TORRENT_SUBDIR),
                posixpath.join(prog_base, TELEGRAM_PROGRESS_SUBDIR))
    # No configured default: derive from the client's own default download dir.
    if client == "qbittorrent":
        from backend.web_app.qbittorrent import qbit_default_dir
        default_dir = qbit_default_dir(cfg)
    else:
        default_dir = (transmission_rpc("session-get", config=cfg).get("download-dir") or "").rstrip("/")
    parent = posixpath.dirname(default_dir)
    if parent and parent != "/":
        return (posixpath.join(parent, TELEGRAM_TORRENT_SUBDIR),
                posixpath.join(parent, TELEGRAM_PROGRESS_SUBDIR))
    return TELEGRAM_TORRENT_SUBDIR, TELEGRAM_PROGRESS_SUBDIR


def torrent_temp_dirs(client, row=None, config=None):
    """Every directory `client` may be keeping an unfinished torrent's data in.

    A torrent downloads into a temp dir and moves to its download dir only once
    the whole torrent completes - so a file that is itself finished can still
    sit in the temp dir. Which temp dir is not recorded anywhere reliable: the
    session-wide one (configured, or whatever the client currently has), the
    Telegram flow's per-torrent progress dir, or qBittorrent's own per-torrent
    `temp_dir` from the list row. Every candidate is returned; the caller stats
    them. Lookups that need the client are best-effort."""
    cfg = _resolve(client, config)
    dirs = [(row or {}).get("temp_dir"), cfg.get("incomplete_dir")]
    try:
        dirs.append(torrent_telegram_dirs(client, cfg)[1])
    except Exception:
        pass
    if client == "transmission":
        try:
            session = transmission_rpc("session-get", config=cfg)
            if session.get("incomplete-dir-enabled"):
                dirs.append(session.get("incomplete-dir"))
        except Exception:
            pass
    out = []
    for d in dirs:
        d = (d or "").rstrip("/")
        if d and d not in out:
            out.append(d)
    return out


def torrent_file_candidates(download_dir, rel_path, temp_dirs):
    """Where a torrent's file can be on the VPS: its final place first, then
    each temp dir (the same relative path, since the client moves it as is)."""
    final = posixpath.join((download_dir or "").rstrip("/"), rel_path)
    return [final] + [posixpath.join(d, rel_path) for d in temp_dirs if d != (download_dir or "").rstrip("/")]


def locate_torrent_file(final_path, sftp):
    """Find a torrent file that is not (yet, or any more) at `final_path`.

    A file pulled from a torrent before the torrent finished is recorded by its
    final path, but sits in the client's temp dir until the torrent completes.
    This finds the torrent whose download dir holds `final_path`, and returns
    the first temp-dir copy that exists - or None. Used on the VPS handler's
    "no such file", so a resume works on either side of the client's move."""
    for client in CLIENTS:
        if not load_torrent_config(client):
            continue
        try:
            rows = torrent_list(client)
        except Exception:
            continue
        for row in rows:
            base = (row.get("download_dir") or "").rstrip("/")
            if not base or not final_path.startswith(base + "/"):
                continue
            rel = final_path[len(base) + 1:]
            for cand in torrent_file_candidates(base, rel, torrent_temp_dirs(client, row))[1:]:
                try:
                    sftp.stat(cand)
                    return cand
                except IOError:
                    continue
    return None


# Back-compat wrapper.
def transmission_telegram_dirs(config=None):
    return torrent_telegram_dirs("transmission", config=config)
