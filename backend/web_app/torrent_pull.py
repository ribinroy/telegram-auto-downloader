"""Which VPS->DownLee transfer, if any, already pulled a torrent.

Shared by the torrent list route (which annotates each row so the UI shows
"Downloaded" instead of offering the pull again) and the torrent watcher's
auto-pull (which must never start a second pull of the same torrent). Keeping
one copy of the matching rules means the button and the automation can't
disagree about whether something is already here.
"""
import os
import posixpath
from pathlib import Path

from backend.database import get_db
from backend.web_app.helpers import local_copy_exists
from backend.web_app.torrent import read_torrent_settings

# Already on the home server, though no transfer record says so - pulled as
# part of the whole torrent, or a pull whose record is gone. Shaped like a
# finished transfer so the UI shows it as downloaded.
ON_DISK = {"id": None, "message_id": None, "status": "done", "progress": 100, "on_disk": True}


def local_base(client, remote):
    """The home-server folder a pull of `remote` lands under: the client's
    `local_dir`, else the 'vps' spec for that path - the same choice the VPS
    handler and the per-file pull make."""
    from backend.config import DOWNLOAD_DIR
    from backend.utils import resolve_spec, spec_folder
    local_dir = ((read_torrent_settings().get(client) or {}).get("local_dir") or "").strip()
    if local_dir:
        return Path(local_dir)
    return spec_folder(resolve_spec('vps', path=remote), DOWNLOAD_DIR / "VPS")


def local_size(path):
    """Bytes on the home server at `path` (a file, or a folder summed)."""
    try:
        if path.is_file():
            return path.stat().st_size
        if path.is_dir():
            total = 0
            for root, _dirs, names in os.walk(path):
                for n in names:
                    try:
                        total += os.path.getsize(os.path.join(root, n))
                    except OSError:
                        pass
            return total
    except OSError:
        pass
    return 0


def vps_transfer_index(include_deleted=False):
    """VPS transfers keyed two ways: `(by_path, by_name)` - the exact remote
    path, and its basename. Downloads come newest-first, so each key holds the
    latest attempt."""
    by_path, by_name = {}, {}
    for d in get_db().get_all_downloads(include_deleted=include_deleted):
        if d.get("downloaded_from") != "vps" or not d.get("url"):
            continue
        remote = d["url"]
        by_path.setdefault(remote, d)
        by_name.setdefault(posixpath.basename(remote.rstrip("/")), d)
    return by_path, by_name


def torrent_remote_path(t):
    """Where a torrent's files really are on the VPS - the path a pull uses."""
    name = t.get("name") or ""
    return t.get("content_path") or posixpath.join((t.get("download_dir") or "").rstrip("/"), name)


def match_transfer(t, index):
    """The transfer that pulled torrent `t`, or None.

    Matching is by the remote path the download button uses (the client's
    `content_path` - where the files really are, which for a qBittorrent
    torrent need not be <download_dir>/<name>), falling back to the basename
    of the recorded path: a torrent finished through the Telegram flow is
    pulled from whichever directory it sat in at the time (temp or final), so
    the exact path can differ from the one it has now."""
    by_path, by_name = index
    path = torrent_remote_path(t)
    on_disk = posixpath.basename(path.rstrip("/"))
    return by_path.get(path) or by_name.get(on_disk) or by_name.get(t.get("name") or "")


def fully_on_disk(t, client):
    """Every byte of a finished torrent is already on the home server, with
    or without a transfer record saying so (e.g. its files pulled one by one)."""
    size = t.get("total_size") or 0
    path = torrent_remote_path(t)
    on_disk = posixpath.basename(path.rstrip("/"))
    return bool((t.get("percent_done") or 0) >= 100 and size and on_disk
                and local_size(local_base(client, path) / on_disk) >= size)


def downlee_block(dl):
    """The `downlee` annotation for a matched transfer. A finished pull whose
    local copy has been deleted since reads as never pulled, so the UI offers
    the download again instead of claiming it's here."""
    if not dl or (dl.get("status") == "done" and not local_copy_exists(dl)):
        return None
    return {
        "id": dl["id"],
        "message_id": dl.get("message_id"),
        "status": dl.get("status"),
        "progress": dl.get("progress") or 0,
    }


def annotate_downlee_transfers(torrents, client):
    """Tag each torrent with the VPS->DownLee transfer that already pulled it."""
    index = vps_transfer_index()
    for t in torrents:
        t["downlee"] = downlee_block(match_transfer(t, index))
        if t["downlee"] is None and fully_on_disk(t, client):
            t["downlee"] = dict(ON_DISK)
    return torrents
