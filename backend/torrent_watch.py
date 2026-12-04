"""Torrent watcher: stop a torrent seeding the moment its download finishes.

A seedbox that keeps every finished torrent uploading is the default everywhere,
and on a home setup that is usually not what you want - the file is already
pulled down to DownLee, and the upload slot is just burning the VPS's bandwidth
allowance. This thread polls each configured client and stops (pauses) anything
that has finished downloading and moved on to seeding.

Two details it is deliberately careful about:

  * **It waits for `seeding`, not for 100%.** Both clients download into a temp
    dir and move the files to their final folder as part of completing; while
    that move runs the torrent is not seeding yet (Transmission finishes the
    move before it changes state, qBittorrent reports `moving`, which the
    normalizer maps to `checking`). Stopping on the raw percentage would race
    that move, and the VPS->DownLee pull would then look for files that are
    still in flight between two directories.
  * **It only stops a torrent once.** Restarting a completed torrent by hand -
    to seed back to a tracker, to re-check it - would otherwise be undone on
    the next tick, which is an infuriating thing to debug. The hashes it has
    already acted on live in memory, so a manual restart sticks until the
    service restarts.

Seeding is a requirement on private trackers, so this is a per-client setting
(`stop_on_complete` in the `torrent_config` blob, toggled in Settings -> VPS)
rather than something the watcher assumes. TORRENT_WATCH=0 turns the thread off
entirely.

**Auto-pull** rides on the same poll: with `auto_pull` on for a client, a torrent
that finishes is handed to the VPS handler and copied to the home server - the
same transfer as the panel's "To DownLee" button, so the download queue, resume
and the network watchdog all apply. Its rules:

  * **Only torrents that finish after it was switched on** (`done_date >=
    auto_pull_since`), so turning it on doesn't pull the client's whole history.
  * **Never a second pull.** A torrent with any VPS transfer record - running,
    failed, stopped, or one the user deleted from the list - is left alone,
    and so is one whose bytes are already on disk. Deleting a download is a
    decision, and the automation must not quietly undo it.
  * **After the move, like the stop.** It waits for seeding (or completed, which
    is a finished torrent already stopped), never the raw percentage.
  * A start the VPS handler refuses is retried on later ticks, up to
    `MAX_PULL_ATTEMPTS`, then given up on with a warning.
"""
import logging
import threading
import time

from backend.config import TORRENT_WATCH_INTERVAL
from backend.web_app.torrent import (
    CLIENTS, auto_pull_enabled, auto_pull_since, load_torrent_config,
    read_torrent_settings, stop_on_complete_enabled, torrent_control, torrent_list,
)

logger = logging.getLogger(__name__)

# Statuses that mean "the data is complete and it is now uploading". Anything
# else - including `checking`, which is where qBittorrent's post-download move
# lands - is left alone.
SEEDING_STATUSES = {"seeding", "seed-wait"}

# A finished torrent is ready to pull once it seeds - or once it has stopped
# after finishing (`completed`), which is where the stop above leaves it.
PULLABLE_STATUSES = SEEDING_STATUSES | {"completed"}

# Refused starts (VPS not configured, SFTP down) before a torrent is given up on.
MAX_PULL_ATTEMPTS = 5


class TorrentWatcher(threading.Thread):
    """Poll every configured torrent client and stop completed torrents."""

    def __init__(self, interval: int = None):
        super().__init__(daemon=True, name="torrent-watch")
        self.interval = interval or TORRENT_WATCH_INTERVAL
        # (client, hash) pairs already stopped once - see the module docstring.
        self._handled = set()
        # (client, hash) pairs auto-pull has dealt with (started, or found
        # already pulled / given up on), and refused attempts per pair.
        self._pulled = set()
        self._pull_attempts = {}

    def run(self):
        while True:
            try:
                self.tick()
            except Exception as e:  # a watcher that dies silently is worse than a noisy one
                logger.error(f"Torrent watcher tick failed: {e}")
            time.sleep(self.interval)

    def tick(self):
        settings = read_torrent_settings()
        seen = set()
        for client in CLIENTS:
            sub = settings.get(client) or {}
            stop, pull = stop_on_complete_enabled(sub), auto_pull_enabled(sub)
            if not sub.get("url") or not (stop or pull):
                continue
            try:
                cfg = load_torrent_config(client)
                torrents = torrent_list(client, config=cfg)
            except Exception as e:
                # The VPS being unreachable is routine; the next tick retries.
                logger.debug(f"Torrent watcher could not list {client}: {e}")
                continue

            for t in torrents:
                seen.add((client, t.get("hash")))

            # Pull before stopping: the stop doesn't touch the files, and a
            # torrent stopped this tick reads `completed` on the next anyway.
            if pull:
                self._auto_pull(client, sub, torrents)
            if stop:
                self._stop_seeding(client, cfg, torrents)

        # Forget torrents that have been removed from their client, so the sets
        # track what is actually there instead of growing for the process's life.
        self._handled &= seen
        self._pulled &= seen
        self._pull_attempts = {k: v for k, v in self._pull_attempts.items() if k in seen}

    def _stop_seeding(self, client, cfg, torrents):
        done = [t for t in torrents
                if t.get("hash") and t.get("status") in SEEDING_STATUSES
                and (client, t["hash"]) not in self._handled]
        for t in done:
            try:
                torrent_control(client, "stop", [t["hash"]], config=cfg)
                self._handled.add((client, t["hash"]))
                logger.info(f"Stopped seeding on {client}: {t.get('name')}")
            except Exception as e:
                # Not marked handled, so the next tick tries again.
                logger.warning(f"Could not stop {t.get('name')} on {client}: {e}")

    def _auto_pull(self, client, sub, torrents):
        since = auto_pull_since(sub)
        if since is None:
            # Switched on without a stamp (hand-edited config): pulling
            # everything would be the wrong guess, so pull nothing.
            logger.debug(f"Auto-pull on {client} has no start time; skipping")
            return
        ready = [t for t in torrents
                 if t.get("hash") and (client, t["hash"]) not in self._pulled
                 and t.get("status") in PULLABLE_STATUSES
                 and (t.get("percent_done") or 0) >= 100
                 and (t.get("done_date") or 0) >= since]
        if not ready:
            return

        from backend.web_app.base import get_web_app
        from backend.web_app.torrent_pull import (
            fully_on_disk, match_transfer, torrent_remote_path, vps_transfer_index,
        )
        web = get_web_app()
        downloader = getattr(web, "vps_downloader", None) if web else None
        if downloader is None:
            return   # not wired yet (startup); the next tick tries again
        # Deleted records count: removing a download from the list is a decision.
        index = vps_transfer_index(include_deleted=True)
        dest = (sub.get("local_dir") or "").strip() or None

        for t in ready:
            key = (client, t["hash"])
            if match_transfer(t, index) or fully_on_disk(t, client):
                self._pulled.add(key)
                continue
            path = torrent_remote_path(t)
            try:
                result = downloader.start_download(path, t.get("total_size") or 0, dest=dest) or {}
            except Exception as e:
                result = {"error": str(e)}
            if result.get("error"):
                attempts = self._pull_attempts.get(key, 0) + 1
                self._pull_attempts[key] = attempts
                if attempts >= MAX_PULL_ATTEMPTS:
                    self._pulled.add(key)
                    logger.warning(f"Auto-pull gave up on {t.get('name')} ({client}) "
                                   f"after {attempts} attempts: {result['error']}")
                else:
                    logger.info(f"Auto-pull of {t.get('name')} ({client}) refused, "
                                f"will retry: {result['error']}")
                continue
            self._pulled.add(key)
            self._pull_attempts.pop(key, None)
            logger.info(f"Auto-pulling {t.get('name')} from {client} to DownLee")
