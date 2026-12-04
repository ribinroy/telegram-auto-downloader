"""Torrent client settings and control. Nothing here reaches a real client:
the dispatchers are stubbed at the module boundary."""
import pytest

from backend.web_app.routes import torrent as troute


@pytest.fixture
def configured(client, db, auth):
    """Save both clients through the real route, so encryption at rest and the
    nested config layout are exercised rather than hand-written."""
    for cl, url in (('transmission', 'http://box:9091'),
                    ('qbittorrent', 'http://box:8080')):
        res = client.post('/api/settings/torrent', headers=auth,
                          json={'client': cl, 'url': url, 'username': 'u',
                                'password': 'secret', 'download_dir': '/dl'})
        assert res.status_code == 200, res.get_data(as_text=True)
    return auth


@pytest.fixture(autouse=True)
def no_live_clients(monkeypatch):
    """apply_torrent_session is best-effort on save; keep it off the network."""
    monkeypatch.setattr(troute, 'apply_torrent_session', lambda cfg: None)


# --- config ---------------------------------------------------------------

def test_config_starts_empty(client, db, auth):
    body = client.get('/api/settings/torrent', headers=auth).get_json()
    assert body['transmission']['configured'] is False
    assert body['qbittorrent']['configured'] is False
    assert body['telegram_default'] is None


def test_saving_a_client_never_echoes_the_password(client, db, configured):
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['has_password'] is True
    assert 'password' not in body['transmission']
    assert 'secret' not in str(body)


def test_a_transmission_url_is_normalized_to_the_rpc_endpoint(client, db, configured):
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['url'].endswith('/transmission/rpc')
    # qBittorrent keeps its base WebUI URL.
    assert body['qbittorrent']['url'] == 'http://box:8080'


def test_a_non_http_url_is_refused(client, db, auth):
    res = client.post('/api/settings/torrent', headers=auth,
                      json={'client': 'transmission', 'url': 'ftp://box'})
    assert res.status_code == 400


def test_an_unknown_client_is_refused(client, db, auth):
    res = client.post('/api/settings/torrent', headers=auth,
                      json={'client': 'deluge', 'url': 'http://box'})
    assert res.status_code == 400


def test_the_first_client_becomes_the_telegram_default(client, db, auth):
    client.post('/api/settings/torrent', headers=auth,
                json={'client': 'qbittorrent', 'url': 'http://box:8080'})
    body = client.get('/api/settings/torrent', headers=auth).get_json()
    assert body['telegram_default'] == 'qbittorrent'


def test_deleting_a_client_clears_it(client, db, configured):
    assert client.delete('/api/settings/torrent?client=transmission',
                         headers=configured).status_code == 200
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['configured'] is False
    assert body['qbittorrent']['configured'] is True


# --- stop on complete -----------------------------------------------------

def test_stop_on_complete_defaults_to_on(client, db, configured):
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['stop_on_complete'] is True


def test_the_toggle_persists(client, db, configured):
    res = client.post('/api/settings/torrent/stop-on-complete', headers=configured,
                      json={'client': 'transmission', 'enabled': False})
    assert res.status_code == 200
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['stop_on_complete'] is False
    assert body['qbittorrent']['stop_on_complete'] is True     # untouched


def test_a_full_save_carries_the_toggle_over(client, db, configured):
    """A save rewrites the sub-config; the flag must not silently reset."""
    client.post('/api/settings/torrent/stop-on-complete', headers=configured,
                json={'client': 'transmission', 'enabled': False})
    client.post('/api/settings/torrent', headers=configured,
                json={'client': 'transmission', 'url': 'http://box:9091'})
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['stop_on_complete'] is False


def test_the_toggle_refuses_an_unconfigured_client(client, db, auth):
    res = client.post('/api/settings/torrent/stop-on-complete', headers=auth,
                      json={'client': 'transmission', 'enabled': True})
    assert res.status_code == 400


# --- hidden ---------------------------------------------------------------

def test_hidden_defaults_to_off_and_persists(client, db, configured):
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['hidden'] is False
    res = client.post('/api/settings/torrent/hidden', headers=configured,
                      json={'client': 'transmission', 'hidden': True})
    assert res.status_code == 200
    client.post('/api/settings/torrent', headers=configured,
                json={'client': 'transmission', 'url': 'http://box:9091'})
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['hidden'] is True              # survives a full save
    assert body['qbittorrent']['hidden'] is False


def test_hidden_refuses_an_unconfigured_client(client, db, auth):
    res = client.post('/api/settings/torrent/hidden', headers=auth,
                      json={'client': 'transmission', 'hidden': True})
    assert res.status_code == 400


# --- actions --------------------------------------------------------------

@pytest.fixture
def captured(monkeypatch):
    calls = []
    monkeypatch.setattr(troute, 'torrent_control',
                        lambda c, a, h, d=False: calls.append((c, a, tuple(h), d)))
    return calls


@pytest.mark.parametrize('action', ['start', 'force-start', 'stop', 'remove', 'verify'])
def test_every_supported_action_is_dispatched(client, db, configured, captured, action):
    res = client.post('/api/torrent/action', headers=configured,
                      json={'client': 'qbittorrent', 'action': action, 'hashes': ['abc']})
    assert res.status_code == 200
    assert captured == [('qbittorrent', action, ('abc',), False)]


def test_an_unknown_action_is_refused(client, db, configured, captured):
    res = client.post('/api/torrent/action', headers=configured,
                      json={'client': 'qbittorrent', 'action': 'destroy', 'hashes': ['a']})
    assert res.status_code == 400
    assert captured == []


def test_hashes_must_be_a_non_empty_list(client, db, configured, captured):
    for hashes in ([], 'abc', None):
        res = client.post('/api/torrent/action', headers=configured,
                          json={'client': 'qbittorrent', 'action': 'stop', 'hashes': hashes})
        assert res.status_code == 400
    assert captured == []


def test_legacy_ids_are_still_accepted_as_hashes(client, db, configured, captured):
    res = client.post('/api/torrent/action', headers=configured,
                      json={'client': 'qbittorrent', 'action': 'stop', 'ids': ['abc']})
    assert res.status_code == 200
    assert captured[0][2] == ('abc',)


def test_delete_data_is_passed_through(client, db, configured, captured):
    client.post('/api/torrent/action', headers=configured,
                json={'client': 'qbittorrent', 'action': 'remove',
                      'hashes': ['abc'], 'delete_data': True})
    assert captured[0][3] is True


# --- add ------------------------------------------------------------------

def test_a_non_magnet_is_refused(client, db, configured):
    res = client.post('/api/torrent/add', headers=configured,
                      json={'client': 'qbittorrent', 'magnet': 'https://example.com/x'})
    assert res.status_code == 400


def test_a_magnet_is_dispatched_and_duplicates_are_reported(
        client, db, configured, monkeypatch):
    monkeypatch.setattr(troute, 'torrent_add_magnet',
                        lambda c, m, download_dir=None: {'name': 'X', 'hash': 'h', 'duplicate': True})
    res = client.post('/api/torrent/add', headers=configured,
                      json={'client': 'qbittorrent', 'magnet': 'magnet:?xt=urn:btih:abc'})
    assert res.get_json()['status'] == 'duplicate'


def test_an_empty_torrent_file_is_refused(client, db, configured):
    import io
    res = client.post('/api/torrent/add-file', headers=configured,
                      data={'client': 'qbittorrent', 'file': (io.BytesIO(b''), 'x.torrent')},
                      content_type='multipart/form-data')
    assert res.status_code == 400


def test_a_torrent_file_upload_is_dispatched(client, db, configured, monkeypatch):
    import io
    seen = {}

    def fake_add(cl, data, download_dir=None):
        seen['client'], seen['bytes'], seen['dir'] = cl, data, download_dir
        return {'name': 'Ubuntu', 'hash': 'h', 'duplicate': False}

    monkeypatch.setattr(troute, 'torrent_add_file', fake_add)
    res = client.post('/api/torrent/add-file', headers=configured,
                      data={'client': 'qbittorrent', 'download_dir': '/watch',
                            'file': (io.BytesIO(b'd4:infod4:name1:ae'), 'x.torrent')},
                      content_type='multipart/form-data')
    assert res.status_code == 200
    assert res.get_json() == {'status': 'added', 'name': 'Ubuntu',
                              'hash': 'h', 'download_dir': '/watch'}
    assert seen['bytes'] == b'd4:infod4:name1:ae'


# --- list -----------------------------------------------------------------

def test_listing_an_unconfigured_client_is_not_an_error(client, db, auth):
    body = client.get('/api/torrent/list?client=transmission', headers=auth).get_json()
    assert body == {'configured': False, 'torrents': []}


def test_listing_annotates_each_torrent_with_its_downlee_transfer(
        client, db, configured, monkeypatch):
    from backend.config import DOWNLOAD_DIR
    (DOWNLOAD_DIR / 'VPS' / 'Show.S01').mkdir(parents=True, exist_ok=True)
    db.add_download(file='Show.S01', status='done', downloaded_from='vps',
                    message_id='m-1', url='/dl/Show.S01', progress=100)
    monkeypatch.setattr(troute, 'torrent_list', lambda c: [
        {'hash': 'h1', 'name': 'Show.S01', 'download_dir': '/dl',
         'percent_done': 100, 'status': 'completed'},
        {'hash': 'h2', 'name': 'Other', 'download_dir': '/dl',
         'percent_done': 50, 'status': 'downloading'},
    ])
    body = client.get('/api/torrent/list?client=qbittorrent', headers=configured).get_json()
    assert body['configured'] is True
    by_hash = {t['hash']: t for t in body['torrents']}
    assert by_hash['h1']['downlee']['message_id'] == 'm-1'
    assert by_hash['h2']['downlee'] is None


# --- per-file pull to DownLee ---------------------------------------------

def _details(percent=100, status='completed', files=None):
    return {
        'torrent': {'hash': 'h1', 'name': 'Show', 'download_dir': '/dl/',
                    'percent_done': percent, 'status': status},
        'files': files if files is not None else [
            {'index': 0, 'path': 'Show/S01/ep01.mkv', 'size': 10, 'percent_done': 100, 'wanted': True},
            {'index': 1, 'path': 'Show/sample.mkv', 'size': 5, 'percent_done': 0, 'wanted': False},
            {'index': 2, 'path': 'Show/../escape.mkv', 'size': 5, 'percent_done': 100, 'wanted': True},
        ],
        'priorities': [], 'rename_renames_folder': False, 'info': {},
    }


class FakeVps:
    def __init__(self):
        self.calls = []

    def start_download(self, remote, size=0, dest=None):
        self.calls.append((remote, size, dest))
        return {'id': len(self.calls), 'message_id': f'm-{len(self.calls)}'}


# Remote files that "exist" for the route's SFTP lookup
sftp_tree = {'files': set()}


class _StatOnlySftp:
    def stat(self, path):
        if path not in sftp_tree['files']:
            raise IOError(2, 'No such file')


class _Ssh:
    def close(self):
        pass


@pytest.fixture
def vps(app, monkeypatch):
    app.vps_downloader = FakeVps()
    sftp_tree['files'] = {'/dl/Show/S01/ep01.mkv', '/dl/Show/../escape.mkv'}
    monkeypatch.setattr(troute, 'open_vps_sftp', lambda: (_Ssh(), _StatOnlySftp()))
    # The Telegram progress dir would ask a live client for its default dir
    monkeypatch.setattr('backend.web_app.torrent.torrent_telegram_dirs',
                        lambda c, cfg=None: ('/dl/telegram/downloads', '/dl/telegram/progress'))
    return app.vps_downloader


def test_a_file_pull_keeps_the_torrent_tree_under_the_local_folder(
        client, db, configured, vps, monkeypatch, tmp_path):
    from backend.web_app.torrent import read_torrent_settings, write_torrent_settings
    settings = read_torrent_settings()
    settings['qbittorrent']['local_dir'] = str(tmp_path / 'tv')
    write_torrent_settings(settings)
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details())
    res = client.post('/api/torrent/files/download', headers=configured,
                      json={'client': 'qbittorrent', 'hash': 'h1', 'indices': [0]})
    assert res.status_code == 200
    assert vps.calls == [('/dl/Show/S01/ep01.mkv', 10, str(tmp_path / 'tv' / 'Show' / 'S01'))]
    assert res.get_json()['started'] == [{'index': 0, 'id': 1, 'message_id': 'm-1'}]


def test_skipped_unknown_and_escaping_files_are_refused(client, db, configured, vps, monkeypatch):
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details())
    res = client.post('/api/torrent/files/download', headers=configured,
                      json={'client': 'qbittorrent', 'hash': 'h1', 'indices': [1, 2, 9]})
    assert res.status_code == 400
    assert [e['index'] for e in res.get_json()['errors']] == [1, 2, 9]
    assert vps.calls == []


def test_a_finished_file_of_an_unfinished_torrent_is_found_in_the_temp_dir(
        client, db, configured, vps, monkeypatch):
    # Not at /dl yet: still in qBittorrent's per-torrent temp dir
    sftp_tree['files'] = {'/tmp-dl/Show/S01/ep01.mkv'}
    details = _details(percent=60, status='downloading')
    details['torrent']['temp_dir'] = '/tmp-dl'
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: details)
    res = client.post('/api/torrent/files/download', headers=configured,
                      json={'client': 'qbittorrent', 'hash': 'h1', 'indices': [0]})
    assert res.status_code == 200
    # Recorded by its final path, so a resume after the client's move still works
    assert vps.calls[0][0] == '/dl/Show/S01/ep01.mkv'


def test_a_file_missing_from_the_vps_is_refused(client, db, configured, vps, monkeypatch):
    sftp_tree['files'] = set()
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details(percent=60, status='downloading'))
    res = client.post('/api/torrent/files/download', headers=configured,
                      json={'client': 'qbittorrent', 'hash': 'h1', 'indices': [0]})
    assert res.status_code == 400
    assert res.get_json()['errors'][0]['error'] == 'File not found on the VPS'
    assert vps.calls == []


def test_details_annotate_each_file_with_its_own_pull(client, db, configured, monkeypatch):
    db.add_download(file='ep01.mkv', status='downloading', downloaded_from='vps',
                    message_id='m-9', url='/dl/Show/S01/ep01.mkv', progress=40)
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details())
    files = client.get('/api/torrent/details?client=qbittorrent&hash=h1',
                       headers=configured).get_json()['files']
    assert files[0]['downlee']['message_id'] == 'm-9'
    assert files[1]['downlee'] is None


def test_a_pull_whose_local_copy_was_deleted_reads_as_not_pulled(
        client, db, configured, monkeypatch, tmp_path):
    kept = tmp_path / 'kept'
    (kept / 'Show' / 'S01').mkdir(parents=True)
    (kept / 'Show' / 'S01' / 'ep01.mkv').write_bytes(b'x')
    db.add_download(file='ep01.mkv', status='done', downloaded_from='vps', message_id='m-1',
                    url='/dl/Show/S01/ep01.mkv', progress=100, dest_base=str(kept / 'Show' / 'S01'))
    # Pulled, then deleted locally
    db.add_download(file='sample.mkv', status='done', downloaded_from='vps', message_id='m-2',
                    url='/dl/Show/sample.mkv', progress=100, dest_base=str(tmp_path / 'gone'))
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details())
    files = client.get('/api/torrent/details?client=qbittorrent&hash=h1',
                       headers=configured).get_json()['files']
    assert files[0]['downlee']['message_id'] == 'm-1'
    assert files[1]['downlee'] is None


def test_a_deleted_local_copy_can_be_pulled_again(db, tmp_path, monkeypatch):
    from backend.vps_handler import VpsDownloader
    old = db.add_download(file='ep01.mkv', status='done', downloaded_from='vps', message_id='m-old',
                          url='/dl/ep01.mkv', progress=100, dest_base=str(tmp_path))
    vps = VpsDownloader({})
    spawned = []
    monkeypatch.setattr(vps, '_spawn', lambda *a: spawned.append(a))

    # Still on disk: refused, as before
    (tmp_path / 'ep01.mkv').write_bytes(b'x')
    assert vps.start_download('/dl/ep01.mkv', dest=str(tmp_path))['error']

    # Deleted locally: the stale record is retired and a fresh pull starts
    (tmp_path / 'ep01.mkv').unlink()
    res = vps.start_download('/dl/ep01.mkv', dest=str(tmp_path))
    assert not res.get('error')
    assert spawned
    live = db.get_vps_downloads_for_path('/dl/ep01.mkv')
    assert [d['message_id'] for d in live] == [res['message_id']]
    assert old['message_id'] not in [d['message_id'] for d in live]


def test_an_unfinished_pull_still_blocks_a_second_one(db, tmp_path, monkeypatch):
    from backend.vps_handler import VpsDownloader
    db.add_download(file='ep01.mkv', status='failed', downloaded_from='vps', message_id='m-old',
                    url='/dl/ep01.mkv', progress=30, dest_base=str(tmp_path))
    vps = VpsDownloader({})
    monkeypatch.setattr(vps, '_spawn', lambda *a: None)
    assert vps.start_download('/dl/ep01.mkv', dest=str(tmp_path))['error']


# --- files already on the home server -------------------------------------

def _local_dir(tmp_path):
    from backend.web_app.torrent import read_torrent_settings, write_torrent_settings
    settings = read_torrent_settings()
    settings['qbittorrent']['local_dir'] = str(tmp_path / 'tv')
    write_torrent_settings(settings)
    return tmp_path / 'tv'


def test_a_file_already_whole_locally_is_skipped_not_pulled(
        client, db, configured, vps, monkeypatch, tmp_path):
    local = _local_dir(tmp_path) / 'Show' / 'S01' / 'ep01.mkv'
    local.parent.mkdir(parents=True)
    local.write_bytes(b'x' * 10)
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details())
    res = client.post('/api/torrent/files/download', headers=configured,
                      json={'client': 'qbittorrent', 'hash': 'h1', 'indices': [0]})
    assert res.status_code == 200
    assert res.get_json()['skipped'] == [{'index': 0}]
    assert vps.calls == []


def test_a_partial_local_file_is_pulled_so_it_resumes(
        client, db, configured, vps, monkeypatch, tmp_path):
    local = _local_dir(tmp_path) / 'Show' / 'S01' / 'ep01.mkv'
    local.parent.mkdir(parents=True)
    local.write_bytes(b'x' * 4)
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details())
    res = client.post('/api/torrent/files/download', headers=configured,
                      json={'client': 'qbittorrent', 'hash': 'h1', 'indices': [0]})
    assert res.get_json()['skipped'] == []
    assert [c[0] for c in vps.calls] == ['/dl/Show/S01/ep01.mkv']


def test_details_mark_a_file_found_on_disk_as_downloaded(
        client, db, configured, monkeypatch, tmp_path):
    local = _local_dir(tmp_path) / 'Show' / 'S01' / 'ep01.mkv'
    local.parent.mkdir(parents=True)
    local.write_bytes(b'x' * 10)
    monkeypatch.setattr(troute, 'torrent_details', lambda c, h: _details())
    body = client.get('/api/torrent/details?client=qbittorrent&hash=h1', headers=configured).get_json()
    by_index = {f['index']: f for f in body['files']}
    assert by_index[0]['downlee']['status'] == 'done'
    assert by_index[0]['downlee']['on_disk'] is True
    assert by_index[1]['downlee'] is None


def test_a_torrent_whose_bytes_are_all_local_lists_as_downloaded(
        client, db, configured, monkeypatch, tmp_path):
    folder = _local_dir(tmp_path) / 'Show'
    (folder / 'S01').mkdir(parents=True)
    (folder / 'S01' / 'ep01.mkv').write_bytes(b'x' * 10)
    monkeypatch.setattr(troute, 'torrent_list', lambda c: [
        {'hash': 'h1', 'name': 'Show', 'download_dir': '/dl', 'total_size': 10,
         'percent_done': 100, 'status': 'completed'},
        {'hash': 'h2', 'name': 'Show', 'download_dir': '/dl', 'total_size': 20,
         'percent_done': 100, 'status': 'completed'},
    ])
    body = client.get('/api/torrent/list?client=qbittorrent', headers=configured).get_json()
    by_hash = {t['hash']: t for t in body['torrents']}
    assert by_hash['h1']['downlee']['on_disk'] is True
    assert by_hash['h2']['downlee'] is None  # only half of it is here


def test_details_recognise_a_file_saved_under_its_renamed_name(
        client, db, configured, monkeypatch, tmp_path):
    from backend.rename import invalidate_rules_cache
    db.add_rename_rule(r'(?<=\w)[._](?=\w)', ' ', name='dots to spaces')
    invalidate_rules_cache()
    try:
        local = _local_dir(tmp_path) / 'Show' / 'S01' / 'ep 01.mkv'
        local.parent.mkdir(parents=True)
        local.write_bytes(b'x' * 10)
        details = _details(files=[
            {'index': 0, 'path': 'Show/S01/ep.01.mkv', 'size': 10, 'percent_done': 100, 'wanted': True},
        ])
        monkeypatch.setattr(troute, 'torrent_details', lambda c, h: details)
        body = client.get('/api/torrent/details?client=qbittorrent&hash=h1', headers=configured).get_json()
        assert body['files'][0]['downlee']['on_disk'] is True
    finally:
        invalidate_rules_cache()


# --- auto-pull -------------------------------------------------------------

def _raw(db, client='transmission'):
    from backend.web_app.torrent import read_torrent_settings
    return read_torrent_settings()[client]


def test_auto_pull_defaults_to_off(client, db, configured):
    body = client.get('/api/settings/torrent', headers=configured).get_json()
    assert body['transmission']['auto_pull'] is False


def test_switching_auto_pull_on_stamps_when(client, db, configured, monkeypatch):
    monkeypatch.setattr(troute.time, 'time', lambda: 1_700_000_000.5)
    res = client.post('/api/settings/torrent/auto-pull', headers=configured,
                      json={'client': 'transmission', 'enabled': True})
    assert res.status_code == 200 and res.get_json()['auto_pull'] is True
    assert _raw(db)['auto_pull_since'] == 1_700_000_000
    assert not _raw(db, 'qbittorrent').get('auto_pull')         # untouched


def test_switching_it_on_again_keeps_the_first_stamp(client, db, configured, monkeypatch):
    """Otherwise a double click would skip whatever finished in between."""
    monkeypatch.setattr(troute.time, 'time', lambda: 100)
    client.post('/api/settings/torrent/auto-pull', headers=configured,
                json={'client': 'transmission', 'enabled': True})
    monkeypatch.setattr(troute.time, 'time', lambda: 200)
    client.post('/api/settings/torrent/auto-pull', headers=configured,
                json={'client': 'transmission', 'enabled': True})
    assert _raw(db)['auto_pull_since'] == 100


def test_switching_it_off_clears_the_stamp(client, db, configured):
    client.post('/api/settings/torrent/auto-pull', headers=configured,
                json={'client': 'transmission', 'enabled': True})
    client.post('/api/settings/torrent/auto-pull', headers=configured,
                json={'client': 'transmission', 'enabled': False})
    raw = _raw(db)
    assert raw['auto_pull'] is False and 'auto_pull_since' not in raw


def test_a_full_save_carries_auto_pull_over(client, db, configured):
    client.post('/api/settings/torrent/auto-pull', headers=configured,
                json={'client': 'transmission', 'enabled': True})
    since = _raw(db)['auto_pull_since']
    client.post('/api/settings/torrent', headers=configured,
                json={'client': 'transmission', 'url': 'http://box:9091', 'auto_pull': False})
    raw = _raw(db)
    assert raw['auto_pull'] is True and raw['auto_pull_since'] == since


@pytest.mark.parametrize('body,status', [
    ({'client': 'deluge', 'enabled': True}, 400),
    ({'client': 'transmission', 'enabled': True}, 400),   # not configured
])
def test_auto_pull_refuses_bad_clients(client, db, auth, body, status):
    res = client.post('/api/settings/torrent/auto-pull', headers=auth, json=body)
    assert res.status_code == status
