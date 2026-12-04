"""Auto-pull: the torrent watcher copying a finished torrent to DownLee on its
own. It starts transfers nobody asked for, so the tests are mostly about when
it must NOT: before it was switched on, twice, after the user deleted a pull,
or while the client is still moving files. No client and no seedbox is
reached - the listing is a fake and the VPS downloader records its calls."""
import pytest

from backend import torrent_watch
from backend.web_app import base as web_base
from backend.web_app.torrent import write_torrent_settings

SINCE = 1_700_000_000


def torrent(hash_='a', status='seeding', pct=100.0, done=SINCE + 60, name=None, size=1000, **over):
    name = name or f'Movie {hash_}'
    t = {'hash': hash_, 'name': name, 'status': status, 'percent_done': pct,
         'done_date': done, 'total_size': size, 'download_dir': '/dl',
         'content_path': f'/dl/{name}'}
    t.update(over)
    return t


class FakeDownloader:
    def __init__(self):
        self.calls = []
        self.result = {'status': 'started', 'message_id': 'm1'}

    def start_download(self, path, size=0, dest=None):
        self.calls.append((path, size, dest))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeWeb:
    def __init__(self, downloader):
        self.vps_downloader = downloader


def settings(client='transmission', **sub):
    cfg = {'url': 'http://t', 'stop_on_complete': False,
           'auto_pull': True, 'auto_pull_since': SINCE}
    cfg.update(sub)
    write_torrent_settings({client: cfg, 'telegram_default': None})


@pytest.fixture
def env(db, monkeypatch):
    listings, controls = {}, []
    downloader = FakeDownloader()
    monkeypatch.setattr(web_base, '_web_app', FakeWeb(downloader))
    monkeypatch.setattr(torrent_watch, 'load_torrent_config', lambda c: {'client': c})
    monkeypatch.setattr(torrent_watch, 'torrent_list', lambda c, config=None: listings.get(c, []))
    monkeypatch.setattr(torrent_watch, 'torrent_control',
                        lambda c, a, h, config=None: controls.append((c, a, tuple(h))))
    settings()
    return torrent_watch.TorrentWatcher(), listings, downloader, controls


def test_a_torrent_finishing_after_switch_on_is_pulled(env):
    w, listings, dl, _ = env
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls == [('/dl/Movie a', 1000, None)]


def test_it_lands_in_the_clients_local_folder(env):
    w, listings, dl, _ = env
    settings(local_dir='/mnt/films')
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls[0][2] == '/mnt/films'


def test_a_completed_stopped_torrent_is_pulled_too(env):
    """`completed` is where stop-on-complete leaves a finished torrent."""
    w, listings, dl, _ = env
    listings['transmission'] = [torrent(status='completed')]
    w.tick()
    assert len(dl.calls) == 1


def test_torrents_finished_before_switch_on_are_left_alone(env):
    w, listings, dl, _ = env
    listings['transmission'] = [torrent(done=SINCE - 1), torrent('b', done=0)]
    w.tick()
    assert dl.calls == []


@pytest.mark.parametrize('status,pct', [
    ('downloading', 40.0), ('checking', 100.0),   # checking = qBittorrent moving files
    ('stopped', 60.0), ('seeding', 99.9),
])
def test_unfinished_or_moving_torrents_wait(env, status, pct):
    w, listings, dl, _ = env
    listings['transmission'] = [torrent(status=status, pct=pct)]
    w.tick()
    assert dl.calls == []


def test_off_by_default(env):
    w, listings, dl, _ = env
    write_torrent_settings({'transmission': {'url': 'http://t', 'stop_on_complete': False}})
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls == []


def test_switched_on_without_a_start_time_pulls_nothing(env):
    """A hand-edited config: guessing 'everything' would be the wrong guess."""
    w, listings, dl, _ = env
    settings(auto_pull_since=None)
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls == []


def test_a_torrent_is_pulled_once(env):
    w, listings, dl, _ = env
    listings['transmission'] = [torrent()]
    w.tick()
    w.tick()
    assert len(dl.calls) == 1


@pytest.mark.parametrize('deleted', [False, True])
def test_an_existing_transfer_record_blocks_it_even_a_deleted_one(env, db, deleted):
    """A user removing a pull from the list must not see it come back."""
    w, listings, dl, _ = env
    d = db.add_download(file='Movie a', status='done', downloaded_from='vps', url='/dl/Movie a')
    if deleted:
        db.delete_download_by_id(d['id'])
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls == []


def test_a_record_from_the_temp_dir_matches_by_name(env, db):
    """The Telegram flow may have pulled it from the temp dir."""
    w, listings, dl, _ = env
    db.add_download(file='Movie a', status='failed', downloaded_from='vps', url='/tmp-dl/Movie a')
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls == []


def test_bytes_already_on_disk_count_as_pulled(env, tmp_path):
    w, listings, dl, _ = env
    settings(local_dir=str(tmp_path))
    (tmp_path / 'Movie a').write_bytes(b'x' * 1000)
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls == []


def test_a_refused_start_is_retried_then_given_up(env):
    w, listings, dl, _ = env
    dl.result = {'error': 'VPS not configured'}
    listings['transmission'] = [torrent()]
    for _ in range(torrent_watch.MAX_PULL_ATTEMPTS + 2):
        w.tick()
    assert len(dl.calls) == torrent_watch.MAX_PULL_ATTEMPTS


def test_a_raising_downloader_counts_as_a_refusal(env):
    w, listings, dl, _ = env
    dl.result = OSError('sftp down')
    listings['transmission'] = [torrent()]
    w.tick()
    assert w._pull_attempts == {('transmission', 'a'): 1}
    dl.result = {'status': 'started'}
    w.tick()
    assert len(dl.calls) == 2 and w._pull_attempts == {}


def test_waits_for_the_downloader_to_be_wired(env, monkeypatch):
    w, listings, dl, _ = env
    monkeypatch.setattr(web_base, '_web_app', None)
    listings['transmission'] = [torrent()]
    w.tick()
    assert w._pulled == set()          # not marked, so it is tried once wired
    monkeypatch.setattr(web_base, '_web_app', FakeWeb(dl))
    w.tick()
    assert len(dl.calls) == 1


def test_pull_and_stop_both_run_on_one_tick(env):
    w, listings, dl, controls = env
    settings(stop_on_complete=True)
    listings['transmission'] = [torrent()]
    w.tick()
    assert len(dl.calls) == 1
    assert controls == [('transmission', 'stop', ('a',))]


def test_stop_only_client_never_pulls(env):
    w, listings, dl, controls = env
    settings(stop_on_complete=True, auto_pull=False)
    listings['transmission'] = [torrent()]
    w.tick()
    assert dl.calls == [] and controls == [('transmission', 'stop', ('a',))]


def test_removed_torrents_are_forgotten(env):
    w, listings, dl, _ = env
    dl.result = {'error': 'nope'}
    listings['transmission'] = [torrent(), torrent('b')]
    w.tick()
    dl.result = {'status': 'started'}
    w.tick()
    listings['transmission'] = []
    w.tick()
    assert w._pulled == set() and w._pull_attempts == {}
