import { useState, useEffect } from 'react';
import { Loader2, AlertCircle, CheckCircle, Check, Plug, FolderPlus, Folder, FolderOpen, Eye, EyeOff, Trash2, Unplug, Server, Magnet, Send, Upload, Download, ChevronDown } from 'lucide-react';
import {
  browseLocal, fetchVpsFolderDeleteImpact,
  type VpsWatchFolder, type VpsFolderUnhideImpact, type TorrentClient, type TorrentClientConfig,
} from '../api';
import {
  useVpsConfig, useVpsFolders, useSaveVpsConfig, useTestVpsConnection, useDeleteVpsConfig,
  useAddVpsFolders, useDeleteVpsFolder, useUpdateVpsFolder,
} from '../hooks/useVps';
import {
  useTorrentConfig, useSaveTorrentConfig, useTestTorrentConnection, useDeleteTorrentConfig,
  useSetTelegramDefault, useSetStopOnComplete, useSetAutoPull, useSetTorrentHidden,
} from '../hooks/useTorrents';
import { FolderBrowser } from './FolderBrowser';
import { ConfirmDialog } from './ConfirmDialog';
import { useErrorToast, useSuccessToast } from '../lib/notify';

export function VpsSettings({ onChange }: { onChange?: () => void }) {
  // Queries
  const configQuery = useVpsConfig();
  const config = configQuery.data ?? null;
  const foldersQuery = useVpsFolders();
  const folders = foldersQuery.data ?? [];
  const torrentConfig = useTorrentConfig().data ?? null;

  // Mutations
  const saveConfigMut = useSaveVpsConfig();
  const testConfigMut = useTestVpsConnection();
  const deleteConfigMut = useDeleteVpsConfig();
  const addFoldersMut = useAddVpsFolders();
  const deleteFolderMut = useDeleteVpsFolder();
  const updateFolderMut = useUpdateVpsFolder();
  const setTgDefaultMut = useSetTelegramDefault();

  // Connection form fields
  const [host, setHost] = useState('');
  const [port, setPort] = useState('22');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  useErrorToast(error, 'VPS connection');
  const [success, setSuccess] = useState<string | null>(null);
  useSuccessToast(success, 'VPS connection');
  const [testResult, setTestResult] = useState<{ success: boolean; message?: string; error?: string } | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  // The watched folder pending removal (null = no dialog open).
  const [folderToDelete, setFolderToDelete] = useState<VpsWatchFolder | null>(null);
  // What removing it would unhide: undefined while checking, null if the check failed.
  const [deleteImpact, setDeleteImpact] = useState<VpsFolderUnhideImpact | null | undefined>(undefined);

  // Watched folders
  const [foldersError, setFoldersError] = useState<string | null>(null);
  useErrorToast(foldersError, 'Watched folders');
  const [browserOpen, setBrowserOpen] = useState(false);
  const [destTarget, setDestTarget] = useState<VpsWatchFolder | null>(null);

  // Derived loading/pending flags
  const loading = configQuery.isLoading;
  const saving = saveConfigMut.isPending;
  const testing = testConfigMut.isPending;
  const removing = deleteConfigMut.isPending;
  const foldersLoading = foldersQuery.isLoading;
  const savingTgDefault = setTgDefaultMut.isPending;

  // Hydrate the form when the saved config (re)loads.
  useEffect(() => {
    setHost(config?.host || '');
    setPort(String(config?.port || 22));
    setUsername(config?.username || '');
    setPassword('');
  }, [config]);

  const handleTelegramDefaultChange = async (client: TorrentClient | null) => {
    try { await setTgDefaultMut.mutateAsync(client); } catch { /* selector reflects last value */ }
  };

  const buildInput = () => ({
    host: host.trim(),
    port: parseInt(port, 10) || 22,
    username: username.trim(),
    remote_path: '',
    ...(password ? { password } : {}),
  });

  const canConnect = host.trim() !== '' && username.trim() !== '';
  const canBrowse = !!config?.configured && !!config?.has_password;

  const handleTest = async () => {
    setError(null);
    setTestResult(null);
    try {
      setTestResult(await testConfigMut.mutateAsync(buildInput()));
    } catch {
      setTestResult({ success: false, error: 'Failed to run connection test' });
    }
  };

  const handleSave = async () => {
    setError(null);
    setSuccess(null);
    try {
      const result = await saveConfigMut.mutateAsync(buildInput());
      if (result.error) {
        setError(result.error);
      } else {
        setSuccess('VPS connection saved');
        setPassword('');
        setTimeout(() => setSuccess(null), 3000);
      }
    } catch {
      setError('Failed to save VPS configuration');
    }
  };

  const handleRemove = async () => {
    setConfirmRemove(false);
    setError(null);
    setSuccess(null);
    setTestResult(null);
    try {
      const result = await deleteConfigMut.mutateAsync();
      if (result.error) {
        setError(result.error);
      } else {
        setPassword('');
        setSuccess('VPS connection removed');
        setTimeout(() => setSuccess(null), 3000);
      }
    } catch {
      setError('Failed to remove VPS connection');
    }
  };

  const handleAddFolders = async (paths: string[]) => {
    setBrowserOpen(false);
    if (paths.length === 0) return;
    setFoldersError(null);
    try {
      await addFoldersMut.mutateAsync(paths);
    } catch {
      setFoldersError('Failed to add folders');
    }
  };

  // Ask the server what the removal would unhide as soon as the dialog opens
  useEffect(() => {
    if (!folderToDelete) return;
    let cancelled = false;
    fetchVpsFolderDeleteImpact(folderToDelete.id)
      .then((impact) => { if (!cancelled) setDeleteImpact(impact); })
      .catch(() => { if (!cancelled) setDeleteImpact(null); });
    return () => { cancelled = true; };
  }, [folderToDelete]);

  const openDeleteFolder = (folder: VpsWatchFolder) => {
    setDeleteImpact(undefined);
    setFolderToDelete(folder);
  };

  const handleDeleteFolder = async (id: number, confirmUnhide: boolean) => {
    setFoldersError(null);
    try {
      await deleteFolderMut.mutateAsync({ id, confirmUnhide });
    } catch (e) {
      setFoldersError(e instanceof Error ? e.message : 'Failed to remove folder');
    }
  };

  const confirmDeleteFolder = () => {
    const folder = folderToDelete;
    if (!folder || deleteImpact === undefined) return; // still checking
    setFolderToDelete(null);
    // The user has seen the unhide warning, so let the server go ahead
    handleDeleteFolder(folder.id, !!deleteImpact?.count);
  };

  const unhideCount = deleteImpact?.count ?? 0;
  const deleteFolderMessage = folderToDelete
    ? `"${folderToDelete.path}" is removed from the watched list${
        folderToDelete.auto_sync ? ', and its hourly autoSync stops' : ''
      }. Nothing is deleted - the files stay on the VPS, and anything already downloaded stays on this server.` +
      (deleteImpact === undefined
        ? '\n\nChecking for hidden downloads…'
        : unhideCount > 0
          ? `\n\n${unhideCount} download${unhideCount === 1 ? ' is' : 's are'} hidden only because of this folder and will show in the default downloads listing:\n` +
            deleteImpact!.sample.map((f) => `• ${f}`).join('\n') +
            (unhideCount > deleteImpact!.sample.length ? `\n…and ${unhideCount - deleteImpact!.sample.length} more` : '')
          : '')
    : '';

  const handleToggleAutoSync = async (folder: VpsWatchFolder) => {
    setFoldersError(null);
    try {
      await updateFolderMut.mutateAsync({ id: folder.id, data: { auto_sync: !folder.auto_sync } });
    } catch {
      setFoldersError('Failed to update autoSync');
    }
  };

  const handleToggleSecured = async (folder: VpsWatchFolder) => {
    setFoldersError(null);
    try {
      await updateFolderMut.mutateAsync({ id: folder.id, data: { is_secured: !folder.is_secured } });
      onChange?.();
    } catch {
      setFoldersError('Failed to update hidden flag');
    }
  };

  const handleSetDestFolder = async (folder: VpsWatchFolder, dest: string | null) => {
    setFoldersError(null);
    try {
      await updateFolderMut.mutateAsync({ id: folder.id, data: { folder: dest } });
      onChange?.();
    } catch {
      setFoldersError('Failed to set destination folder');
    }
  };

  const statusPill = config?.configured ? (
    <span
      className="flex items-center gap-1.5 text-xs bg-green-500/15 text-green-400 border border-green-500/30 rounded-full px-2.5 py-1 shrink-0"
      title={`${config.username}@${config.host}:${config.port}${config.has_password ? ' (password saved)' : ' (no password saved)'}`}
    >
      <span className="w-1.5 h-1.5 rounded-full bg-green-400" />
      Configured
    </span>
  ) : config ? (
    <span className="flex items-center gap-1.5 text-xs bg-slate-700/60 text-slate-400 border border-slate-600 rounded-full px-2.5 py-1 shrink-0">
      <span className="w-1.5 h-1.5 rounded-full bg-slate-500" />
      Not configured
    </span>
  ) : (
    <span className="flex items-center gap-1.5 text-xs bg-amber-500/15 text-amber-400 border border-amber-500/30 rounded-full px-2.5 py-1 shrink-0">
      <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
      Unavailable
    </span>
  );

  return (
    <>
      {/* Title row with status to the right */}
      <div className="flex items-center justify-between gap-3 mb-5 pb-4 border-b border-slate-700/60">
        <div className="flex items-center gap-2 min-w-0">
          <Server className="w-5 h-5 text-cyan-400 shrink-0" />
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-white leading-tight">VPS Connection</h2>
            <p className="text-xs text-slate-400 truncate">
              {config?.configured
                ? `${config.username}@${config.host}:${config.port}`
                : 'Remote SSH/SFTP server'}
            </p>
          </div>
        </div>
        {!loading && statusPill}
      </div>

      <p className="text-sm text-slate-400 mb-4">
        Connect to a remote server over SSH/SFTP to browse and download files from watched folders.
      </p>

      {loading ? (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="w-6 h-6 text-cyan-500 animate-spin" />
        </div>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); handleSave(); }} className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2">
              <label className="block text-sm text-slate-400 mb-1">Host</label>
              <input
                type="text"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                placeholder="e.g., your-box.seedhost.eu"
                className="w-full bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-cyan-500 transition-colors"
                required
              />
            </div>
            <div>
              <label className="block text-sm text-slate-400 mb-1">Port</label>
              <input
                type="number"
                value={port}
                onChange={(e) => setPort(e.target.value)}
                placeholder="22"
                className="w-full bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-cyan-500 transition-colors"
              />
            </div>
          </div>

          <div>
            <label className="block text-sm text-slate-400 mb-1">Username</label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="e.g., myuser"
              autoComplete="off"
              className="w-full bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-cyan-500 transition-colors"
              required
            />
          </div>

          <div>
            <label className="block text-sm text-slate-400 mb-1">Password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={config?.has_password ? '•••••••• (leave blank to keep saved password)' : 'SSH password'}
              autoComplete="new-password"
              className="w-full bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-cyan-500 transition-colors"
            />
            <p className="text-xs text-slate-500 mt-1">
              Stored encrypted at rest (Fernet, keyed off your JWT secret). Never sent back to the browser.
            </p>
          </div>

          {testResult && (
            <div className={`flex items-center gap-2 border rounded-lg p-3 text-sm ${
              testResult.success
                ? 'bg-green-500/20 border-green-500/50 text-green-400'
                : 'bg-red-500/20 border-red-500/50 text-red-400'
            }`}>
              {testResult.success ? <CheckCircle className="w-4 h-4 shrink-0" /> : <AlertCircle className="w-4 h-4 shrink-0" />}
              <span>{testResult.success ? testResult.message : testResult.error}</span>
            </div>
          )}

          <div className="flex gap-2 pt-1">
            <button
              type="button"
              onClick={handleTest}
              disabled={testing || saving || !canConnect}
              className="flex-1 bg-slate-600 hover:bg-slate-500 text-white font-medium py-2 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
            >
              {testing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plug className="w-4 h-4" />}
              Test
            </button>
            <button
              type="submit"
              disabled={saving || testing || !canConnect}
              className="flex-1 bg-cyan-600 hover:bg-cyan-700 text-white font-medium py-2 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
            >
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
              Done
            </button>
            {config?.configured && (
              <button
                type="button"
                onClick={() => setConfirmRemove(true)}
                disabled={removing || saving || testing}
                title="Remove the saved VPS connection"
                className="px-3 bg-red-500/10 hover:bg-red-500/20 border border-red-500/40 text-red-400 font-medium py-2 rounded-lg transition-colors disabled:opacity-50 flex items-center justify-center"
              >
                {removing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Unplug className="w-4 h-4" />}
              </button>
            )}
          </div>
        </form>
      )}

      {/* Torrent clients (Transmission + qBittorrent) */}
      <div className="mt-6 pt-5 border-t border-slate-700/60">
        <div className="mb-3">
          <h3 className="text-sm font-semibold text-white flex items-center gap-2">
            <Magnet className="w-4 h-4 text-purple-400" /> Torrent Clients
          </h3>
          <p className="text-xs text-slate-400">
            Configure either or both. Paste a magnet on the downloads page and pick the client to send it to.
          </p>
        </div>

        <div className="space-y-4">
          <TorrentClientCard
            client="transmission"
            label="Transmission"
            data={torrentConfig?.transmission}
            canBrowse={canBrowse}
          />
          <TorrentClientCard
            client="qbittorrent"
            label="qBittorrent"
            data={torrentConfig?.qbittorrent}
            canBrowse={canBrowse}
          />
        </div>

        {/* Fallback client for Telegram magnets (per-channel overrides live in Settings → Telegram) */}
        {(torrentConfig?.transmission?.configured || torrentConfig?.qbittorrent?.configured) && (
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Send className="w-4 h-4 text-cyan-400 shrink-0" />
            <label className="text-sm text-slate-300">Fallback client for Telegram magnets</label>
            <select
              value={torrentConfig?.telegram_default ?? ''}
              onChange={(e) => handleTelegramDefaultChange((e.target.value || null) as TorrentClient | null)}
              disabled={savingTgDefault}
              className="bg-slate-700/50 border border-slate-600 rounded-lg py-1.5 px-2 text-sm text-white focus:outline-none focus:border-cyan-500 transition-colors disabled:opacity-50"
            >
              <option value="">None</option>
              {torrentConfig?.transmission?.configured && <option value="transmission">Transmission</option>}
              {torrentConfig?.qbittorrent?.configured && <option value="qbittorrent">qBittorrent</option>}
            </select>
            {savingTgDefault && <Loader2 className="w-4 h-4 animate-spin text-slate-400" />}
            <p className="w-full text-xs text-slate-500">
              Used when a monitored channel has no client of its own. Set per-channel targets under Settings → Telegram.
            </p>
          </div>
        )}
      </div>

      {/* Watched folders */}
      <div className="mt-6 pt-5 border-t border-slate-700/60">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h3 className="text-sm font-semibold text-white">Watched Folders</h3>
            <p className="text-xs text-slate-400">Remote folders to browse and download from.</p>
          </div>
          <button
            onClick={() => setBrowserOpen(true)}
            disabled={!canBrowse}
            title={canBrowse ? 'Browse remote folders' : 'Save the connection (with password) first to browse'}
            className="flex items-center gap-2 bg-cyan-600 hover:bg-cyan-500 disabled:bg-slate-700 disabled:text-slate-500 disabled:cursor-not-allowed text-white text-sm py-2 px-3 rounded-lg transition-colors shrink-0"
          >
            <FolderPlus className="w-4 h-4" />
            Browse
          </button>
        </div>

        {!canBrowse && (
          <p className="text-xs text-amber-400/80 mb-3">
            Save the connection with a password above to browse and add folders.
          </p>
        )}

        {foldersLoading ? (
          <div className="flex items-center justify-center py-6">
            <Loader2 className="w-5 h-5 text-cyan-500 animate-spin" />
          </div>
        ) : folders.length === 0 ? (
          <div className="text-center py-6 text-slate-500">
            <Folder className="w-7 h-7 mx-auto mb-2 opacity-50" />
            <p className="text-sm">No folders watched yet</p>
          </div>
        ) : (
          <div className="space-y-2">
            {folders.map((f) => {
              const inactive = f.active === false;
              return (
                <div
                  key={f.id}
                  className={`flex items-center gap-2 rounded-lg p-2.5 ${inactive ? 'bg-slate-800/30' : 'bg-slate-700/30'}`}
                >
                  <Folder className={`w-4 h-4 shrink-0 ${inactive ? 'text-slate-500' : 'text-cyan-400'}`} />
                  <div className="flex-1 min-w-0">
                    <span className={`block text-sm truncate ${inactive ? 'text-slate-400' : 'text-slate-200'}`} title={f.path}>{f.path}</span>
                    {inactive ? (
                      <span className="text-[11px] text-slate-500">
                        {f.username ? `${f.username}@${f.host}` : f.host} — connect to this VPS to change its settings
                      </span>
                    ) : (
                      <span className="block text-[11px] text-slate-500 truncate" title={f.folder || undefined}>
                        → {f.folder || 'default folder (Downloads/VPS)'}
                      </span>
                    )}
                  </div>
                  {/* Destination folder picker — downloads from this folder land here */}
                  <button
                    onClick={() => setDestTarget(f)}
                    disabled={inactive}
                    title={f.folder ? `Destination: ${f.folder} (click to change)` : 'Pick a destination folder'}
                    className={`p-1.5 rounded-lg transition-colors shrink-0 disabled:opacity-50 disabled:cursor-not-allowed ${
                      f.folder ? 'bg-cyan-500/20 text-cyan-300' : 'bg-slate-600/40 text-slate-400 hover:text-white'
                    }`}
                  >
                    <FolderOpen className="w-4 h-4" />
                  </button>
                  {/* Hidden toggle — hide this folder's downloads from the default view */}
                  <button
                    onClick={() => handleToggleSecured(f)}
                    disabled={inactive}
                    title={f.is_secured ? 'Hidden from the default view (click to show)' : 'Visible (click to hide)'}
                    className={`p-1.5 rounded-lg transition-colors shrink-0 disabled:opacity-50 disabled:cursor-not-allowed ${
                      f.is_secured ? 'bg-amber-500/20 text-amber-400' : 'bg-slate-600/40 text-slate-400 hover:text-white'
                    }`}
                  >
                    {f.is_secured ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                  {/* autoSync toggle - only for folders on the current connection */}
                  <button
                    onClick={() => handleToggleAutoSync(f)}
                    disabled={inactive}
                    title={inactive ? 'Connect to this VPS to change autoSync' : (f.auto_sync ? 'autoSync on — checks hourly for new files' : 'autoSync off')}
                    className={`flex items-center gap-1.5 text-xs px-2 py-1 rounded-lg transition-colors shrink-0 disabled:cursor-not-allowed ${
                      f.auto_sync && !inactive
                        ? 'bg-purple-500/20 text-purple-300 border border-purple-500/30'
                        : 'bg-slate-600/40 text-slate-400 border border-transparent'
                    }`}
                  >
                    <span className={`w-2 h-2 rounded-full ${f.auto_sync && !inactive ? 'bg-purple-400' : 'bg-slate-500'}`} />
                    autoSync
                  </button>
                  {/* Always available: removing a watched folder only deletes a
                      database row (and an in-memory autoSync baseline), so it
                      must not require reaching the VPS it belongs to -
                      otherwise a folder on a server you no longer have is
                      stuck in the list forever. */}
                  <button
                    onClick={() => openDeleteFolder(f)}
                    className="p-1.5 bg-slate-600/50 hover:bg-red-500/20 text-slate-400 hover:text-red-400 rounded-lg transition-colors shrink-0"
                    title={inactive ? 'Remove folder (no connection needed)' : 'Remove folder'}
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <FolderBrowser
        isOpen={browserOpen}
        onClose={() => setBrowserOpen(false)}
        onConfirm={handleAddFolders}
        alreadyAdded={folders.map(f => f.path)}
      />

      {/* Local destination picker for a watched folder */}
      <FolderBrowser
        isOpen={destTarget !== null}
        onClose={() => setDestTarget(null)}
        browseFn={browseLocal}
        singleSelect
        title="Destination folder for this watched folder"
        initialPath={destTarget?.folder || null}
        onConfirm={(paths) => {
          if (destTarget) handleSetDestFolder(destTarget, paths[0] || null);
          setDestTarget(null);
        }}
      />

      <ConfirmDialog
        isOpen={folderToDelete !== null}
        title={unhideCount > 0 ? 'Hidden downloads will become visible' : 'Stop watching this folder?'}
        message={deleteFolderMessage}
        confirmText={deleteImpact === undefined ? 'Checking…' : unhideCount > 0 ? 'Remove and show them' : 'Remove'}
        variant={unhideCount > 0 ? 'warning' : 'danger'}
        onConfirm={confirmDeleteFolder}
        onCancel={() => setFolderToDelete(null)}
      />

      <ConfirmDialog
        isOpen={confirmRemove}
        title="Remove VPS connection?"
        message="This deletes the saved host, username and password. Your watched folders are kept, but browsing is disabled until you reconnect."
        confirmText="Remove"
        variant="danger"
        onConfirm={handleRemove}
        onCancel={() => setConfirmRemove(false)}
      />
    </>
  );
}

// Matches TORRENT_WATCH_INTERVAL on the backend; only used for the blurb.
const TORRENT_WATCH_SECONDS = 30;

function TorrentClientCard({
  client, label, data, canBrowse,
}: {
  client: TorrentClient;
  label: string;
  data?: TorrentClientConfig;
  canBrowse: boolean;
}) {
  const saveMut = useSaveTorrentConfig();
  const testMut = useTestTorrentConnection();
  const removeMut = useDeleteTorrentConfig();
  const seedMut = useSetStopOnComplete();
  const pullMut = useSetAutoPull();
  const hiddenMut = useSetTorrentHidden();

  const [url, setUrl] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [downloadDir, setDownloadDir] = useState('');
  const [incompleteDir, setIncompleteDir] = useState('');
  const [localDir, setLocalDir] = useState('');
  const [error, setError] = useState<string | null>(null);
  useErrorToast(error, 'Torrent client');
  const [success, setSuccess] = useState<string | null>(null);
  useSuccessToast(success, 'Torrent client');
  const [testResult, setTestResult] = useState<{ success: boolean; message?: string; error?: string } | null>(null);
  // Which folder field is currently picking a path (local_dir browses the home server).
  const [picking, setPicking] = useState<null | 'download_dir' | 'incomplete_dir' | 'local_dir'>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  // Collapsed by default: the form is only needed when (re)configuring.
  const [open, setOpen] = useState(false);

  const saving = saveMut.isPending;
  const testing = testMut.isPending;
  const removing = removeMut.isPending;
  const configured = !!data?.configured;
  const hasPassword = !!data?.has_password;
  const isTransmission = client === 'transmission';

  // Hydrate the form whenever the saved config (re)loads.
  useEffect(() => {
    setUrl(data?.url || '');
    setUsername(data?.username || '');
    setPassword('');
    setDownloadDir(data?.download_dir || '');
    setIncompleteDir(data?.incomplete_dir || '');
    setLocalDir(data?.local_dir || '');
  }, [data]);

  const input = () => ({
    url: url.trim(),
    username: username.trim(),
    download_dir: downloadDir.trim(),
    incomplete_dir: incompleteDir.trim(),
    local_dir: localDir.trim(),
    ...(password ? { password } : {}),
  });

  const handleTest = async () => {
    setError(null);
    setTestResult(null);
    try {
      setTestResult(await testMut.mutateAsync({ client, config: input() }));
    } catch {
      setTestResult({ success: false, error: 'Failed to run connection test' });
    }
  };

  const handleSave = async () => {
    setError(null);
    setSuccess(null);
    try {
      const result = await saveMut.mutateAsync({ client, config: input() });
      if (result.error) {
        setError(result.error);
      } else if (result.warning) {
        setError(result.warning);
      } else {
        setSuccess(`${label} saved`);
        setTimeout(() => setSuccess(null), 3000);
      }
    } catch {
      setError(`Failed to save ${label}`);
    }
  };

  const handleRemove = async () => {
    setConfirmRemove(false);
    setError(null);
    setTestResult(null);
    try {
      await removeMut.mutateAsync(client);
      setPassword('');
    } catch {
      setError(`Failed to remove ${label}`);
    }
  };

  const folderField = (
    field: 'download_dir' | 'incomplete_dir' | 'local_dir', value: string,
    setValue: (v: string) => void, title: string, placeholder: string, help: string,
  ) => {
    // local_dir browses the home server (always available); the VPS-side
    // folders need a saved connection to browse.
    const isLocal = field === 'local_dir';
    const canPick = isLocal || canBrowse;
    return (
      <div>
        <label className="block text-sm text-slate-400 mb-1">{title}</label>
        <div className="flex gap-2">
          <input
            type="text"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder={placeholder}
            className="flex-1 bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-purple-500 transition-colors"
          />
          <button
            type="button"
            onClick={() => setPicking(field)}
            disabled={!canPick}
            title={canPick ? (isLocal ? 'Browse home-server folders' : 'Browse remote folders')
              : 'Save the VPS connection (with password) above to browse'}
            className="px-3 bg-slate-600 hover:bg-slate-500 disabled:bg-slate-700 disabled:text-slate-500 disabled:cursor-not-allowed text-white rounded-lg transition-colors flex items-center"
          >
            <FolderOpen className="w-4 h-4" />
          </button>
        </div>
        <p className="text-xs text-slate-500 mt-1">{help}</p>
      </div>
    );
  };

  return (
    <div className="rounded-xl border border-slate-700/60 bg-slate-800/30 p-3 sm:p-4">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        aria-expanded={open}
        className={`w-full flex items-center justify-between gap-2 text-left ${open ? 'mb-3' : ''}`}
      >
        <h4 className="text-sm font-semibold text-white">{label}</h4>
        <span className="flex items-center gap-2 shrink-0">
          {configured && data?.hidden && (
            <span className="flex items-center gap-1 text-xs bg-slate-700/50 text-slate-400 border border-slate-600 rounded-full px-2.5 py-1">
              <EyeOff className="w-3 h-3" />
              Hidden
            </span>
          )}
          {configured && (
            <span className="flex items-center gap-1.5 text-xs bg-green-500/15 text-green-400 border border-green-500/30 rounded-full px-2.5 py-1">
              <span className="w-1.5 h-1.5 rounded-full bg-green-400" />
              Configured
            </span>
          )}
          <ChevronDown className={`w-4 h-4 text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`} />
        </span>
      </button>

      {open && (
      <div className="space-y-3">
        <div>
          <label className="block text-sm text-slate-400 mb-1">{isTransmission ? 'Web/RPC URL' : 'WebUI URL'}</label>
          <input
            type="text"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={isTransmission
              ? 'e.g., https://your-box.seedhost.eu/user/transmission/web/'
              : 'e.g., https://your-box.seedhost.eu/qbittorrent/'}
            className="w-full bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-purple-500 transition-colors"
          />
          <p className="text-xs text-slate-500 mt-1">
            {isTransmission
              ? 'The Transmission web UI URL works — it is normalized to the RPC endpoint on save.'
              : 'The base qBittorrent WebUI URL.'}
          </p>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block text-sm text-slate-400 mb-1">Username</label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="off"
              className="w-full bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-purple-500 transition-colors"
            />
          </div>
          <div>
            <label className="block text-sm text-slate-400 mb-1">Password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={hasPassword ? '•••••••• (leave blank to keep saved password)' : 'WebUI password'}
              autoComplete="new-password"
              className="w-full bg-slate-700/50 border border-slate-600 rounded-lg py-2 px-3 text-white placeholder-slate-400 focus:outline-none focus:border-purple-500 transition-colors"
            />
          </div>
        </div>

        {folderField('download_dir', downloadDir, setDownloadDir,
          'Default download folder (VPS)',
          'e.g., /home/user/downloads (leave blank for the client default)',
          'Remote path where completed torrents land when no folder is chosen for a magnet.')}

        {folderField('incomplete_dir', incompleteDir, setIncompleteDir,
          'Temp (incomplete) folder',
          'e.g., /home/user/downloads/.incomplete (leave blank to disable)',
          'Active torrents download here, then move to the destination folder when complete.')}

        {folderField('local_dir', localDir, setLocalDir,
          'Default local folder (home server)',
          'e.g., /mnt/media/torrents (leave blank for the VPS source default)',
          'Where this client’s torrents land on the home server when pulled to DownLee.')}

        {/* Seeding. Saved on its own the moment it is flipped - it is a
            behaviour switch, not part of the connection form. */}
        {configured && (
          <label className="flex items-start gap-2.5 p-2.5 bg-slate-900/40 border border-slate-700/60 rounded-lg cursor-pointer">
            <input
              type="checkbox"
              checked={data?.stop_on_complete ?? true}
              disabled={seedMut.isPending}
              onChange={(e) => seedMut.mutate({ client, enabled: e.target.checked })}
              className="mt-0.5 w-4 h-4 accent-purple-500 shrink-0"
            />
            <span className="min-w-0">
              <span className="flex items-center gap-1.5 text-sm text-white">
                <Upload className="w-3.5 h-3.5 text-purple-400 shrink-0" />
                Stop seeding when complete
                {seedMut.isPending && <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-400" />}
              </span>
              <span className="block text-xs text-slate-500 mt-0.5">
                DownLee checks this client every {TORRENT_WATCH_SECONDS}s and pauses a torrent once it
                finishes downloading. Turn it off if the tracker needs you to seed.
              </span>
            </span>
          </label>
        )}

        {/* Auto-pull. Same idea: its own route, saved on flip. */}
        {configured && (
          <label className="flex items-start gap-2.5 p-2.5 bg-slate-900/40 border border-slate-700/60 rounded-lg cursor-pointer">
            <input
              type="checkbox"
              checked={data?.auto_pull ?? false}
              disabled={pullMut.isPending}
              onChange={(e) => pullMut.mutate({ client, enabled: e.target.checked })}
              className="mt-0.5 w-4 h-4 accent-purple-500 shrink-0"
            />
            <span className="min-w-0">
              <span className="flex items-center gap-1.5 text-sm text-white">
                <Download className="w-3.5 h-3.5 text-purple-400 shrink-0" />
                Pull to DownLee when complete
                {pullMut.isPending && <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-400" />}
              </span>
              <span className="block text-xs text-slate-500 mt-0.5">
                A torrent that finishes on the VPS is copied to {data?.local_dir ? <span className="font-mono">{data.local_dir}</span> : 'the VPS source folder'} within
                ~{TORRENT_WATCH_SECONDS}s. Only torrents that finish after you turn this on; anything
                already pulled, or removed from the downloads list, is left alone.
              </span>
            </span>
          </label>
        )}

        {configured && (
          <label className="flex items-start gap-2.5 p-2.5 bg-slate-900/40 border border-slate-700/60 rounded-lg cursor-pointer">
            <input
              type="checkbox"
              checked={data?.hidden ?? false}
              disabled={hiddenMut.isPending}
              onChange={(e) => hiddenMut.mutate({ client, hidden: e.target.checked })}
              className="mt-0.5 w-4 h-4 accent-purple-500 shrink-0"
            />
            <span className="min-w-0">
              <span className="flex items-center gap-1.5 text-sm text-white">
                <EyeOff className="w-3.5 h-3.5 text-purple-400 shrink-0" />
                Hidden
                {hiddenMut.isPending && <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-400" />}
              </span>
              <span className="block text-xs text-slate-500 mt-0.5">
                Leave this client out of the VPS tabs and the add dialog until secured items are
                shown (double-click Live).
              </span>
            </span>
          </label>
        )}

        {testResult && (
          <div className={`flex items-center gap-2 border rounded-lg p-3 text-sm ${
            testResult.success
              ? 'bg-green-500/20 border-green-500/50 text-green-400'
              : 'bg-red-500/20 border-red-500/50 text-red-400'
          }`}>
            {testResult.success ? <CheckCircle className="w-4 h-4 shrink-0" /> : <AlertCircle className="w-4 h-4 shrink-0" />}
            <span>{testResult.success ? testResult.message : testResult.error}</span>
          </div>
        )}

        <div className="flex gap-2">
          <button
            type="button"
            onClick={handleTest}
            disabled={testing || saving || !url.trim()}
            className="flex-1 bg-slate-600 hover:bg-slate-500 text-white font-medium py-2 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
          >
            {testing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plug className="w-4 h-4" />}
            Test
          </button>
          <button
            type="button"
            onClick={handleSave}
            disabled={saving || testing || !url.trim()}
            className="flex-1 bg-purple-600 hover:bg-purple-500 text-white font-medium py-2 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
            Save
          </button>
          {configured && (
            <button
              type="button"
              onClick={() => setConfirmRemove(true)}
              disabled={removing}
              title={`Remove the saved ${label} client`}
              className="px-3 bg-red-500/10 hover:bg-red-500/20 border border-red-500/40 text-red-400 font-medium py-2 rounded-lg transition-colors disabled:opacity-50 flex items-center justify-center"
            >
              {removing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Unplug className="w-4 h-4" />}
            </button>
          )}
        </div>
      </div>
      )}

      <FolderBrowser
        isOpen={picking !== null}
        onClose={() => setPicking(null)}
        singleSelect
        {...(picking === 'local_dir' ? { browseFn: browseLocal } : {})}
        title={
          picking === 'local_dir' ? 'Local folder on the home server'
            : picking === 'incomplete_dir' ? 'Temp folder on the VPS'
              : 'Default download folder on the VPS'
        }
        initialPath={(picking === 'local_dir' ? localDir : picking === 'incomplete_dir' ? incompleteDir : downloadDir) || null}
        onConfirm={(paths) => {
          const p = paths[0] || '';
          if (picking === 'local_dir') setLocalDir(p);
          else if (picking === 'incomplete_dir') setIncompleteDir(p);
          else if (picking === 'download_dir') setDownloadDir(p);
          setPicking(null);
        }}
      />

      <ConfirmDialog
        isOpen={confirmRemove}
        title={`Remove ${label}?`}
        message={`This deletes the saved ${label} URL, username and password. Torrents already on the VPS keep running - DownLee just stops talking to this client until you configure it again.`}
        confirmText="Remove"
        variant="danger"
        onConfirm={handleRemove}
        onCancel={() => setConfirmRemove(false)}
      />
    </div>
  );
}
