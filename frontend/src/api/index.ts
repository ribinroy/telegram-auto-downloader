import type { DownloadsResponse, Stats, UrlCheckResult, Download, SourceMapping, AnalyticsData, QueueState, StopAllResult } from '../types';

export const API_BASE = import.meta.env.DEV ? (import.meta.env.VITE_API_BASE || 'http://localhost:4444') : '';
const TOKEN_KEY = 'auth_token';
const REFRESH_KEY = 'refresh_token';
const MEDIA_TOKEN_KEY = 'media_token';

export type SortBy = 'created_at' | 'file' | 'status' | 'progress';
export type SortOrder = 'asc' | 'desc';

// Auth helpers
//
// The access token is short-lived (~30 min) and sent with every request; the
// refresh token is long-lived and exchanged for a new pair by authFetch when
// the access token expires. Both are revocable server-side.
export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

export function setTokens(token: string, refreshToken?: string): void {
  localStorage.setItem(TOKEN_KEY, token);
  if (refreshToken) localStorage.setItem(REFRESH_KEY, refreshToken);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(MEDIA_TOKEN_KEY);
}

// --- Transparent token refresh ---------------------------------------------

/** Called when the session is truly gone, so the app can show the login page. */
let onSessionExpired: () => void = () => {
  clearToken();
  window.location.reload();
};

export function setSessionExpiredHandler(fn: () => void): void {
  onSessionExpired = fn;
}

/** In-flight refresh, shared so N concurrent 401s trigger one exchange. */
let refreshInFlight: Promise<string | null> | null = null;

async function refreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    try {
      // Inside the try so the slot below is always cleared: a 401 with no
      // refresh token stored used to leave this null promise in place for
      // good, and every later 401 - after signing in again in the same tab -
      // reused it and ended the session instead of refreshing.
      const refreshToken = getRefreshToken();
      if (!refreshToken) return null;
      const response = await fetch(`${API_BASE}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!response.ok) return null;
      const data = await response.json();
      if (!data.token) return null;
      setTokens(data.token, data.refresh_token);
      // A refresh doesn't bump token_version, so the media token stays valid.
      // It used to be removed here with nothing minting a new one until a
      // reload - every <video>/<img> URL built after the first refresh then
      // carried an empty token and got a 401.
      return data.token as string;
    } catch {
      return null;
    } finally {
      // Cleared on the next tick so callers awaiting this promise still see it.
      setTimeout(() => { refreshInFlight = null; }, 0);
    }
  })();

  return refreshInFlight;
}

/**
 * fetch() with the access token attached, retrying once through a token
 * refresh if the server says the token expired. A refresh failure means the
 * session was revoked or ran out - hand off to the session-expired handler.
 */
export async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`;
  const send = (token: string | null) => fetch(url, {
    ...init,
    headers: {
      ...(init.headers || {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });

  let response = await send(getToken());
  if (response.status !== 401) return response;

  // Read the code without consuming the body the caller may still want.
  const code = await response.clone().json().then(d => d?.code).catch(() => undefined);
  if (code === 'password_change_required') return response;

  const fresh = await refreshAccessToken();
  if (!fresh) {
    onSessionExpired();
    return response;
  }

  response = await send(fresh);
  if (response.status === 401) onSessionExpired();
  return response;
}

// Auth API
export interface LoginResponse {
  token: string;
  refresh_token: string;
  expires_in: number;
  user: { id: number; username: string };
  must_change_password?: boolean;
}

export interface VerifyResult {
  valid: boolean;
  mustChangePassword: boolean;
}

export async function login(username: string, password: string): Promise<LoginResponse> {
  const response = await fetch(`${API_BASE}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.error || 'Login failed');
  }
  return response.json();
}

export async function verifyToken(): Promise<VerifyResult> {
  const token = getToken();
  if (!token) return { valid: false, mustChangePassword: false };

  const response = await authFetch(`/api/auth/verify`);
  if (!response.ok) return { valid: false, mustChangePassword: false };
  const data = await response.json().catch(() => ({}));
  return { valid: true, mustChangePassword: !!data.must_change_password };
}

export async function updatePassword(currentPassword: string, newPassword: string): Promise<void> {
  const response = await authFetch(`/api/auth/password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.error || 'Failed to update password');
  }
  // Changing the password signs out every other device, this one included -
  // the response carries a replacement pair so the current tab stays signed in.
  const data = await response.json().catch(() => null);
  if (data?.token) {
    setTokens(data.token, data.refresh_token);
    localStorage.removeItem(MEDIA_TOKEN_KEY);
    await ensureMediaToken(true);
  }
}

/** Revoke just this device's session, then forget the tokens locally. */
export async function logout(): Promise<void> {
  const refreshToken = getRefreshToken();
  if (refreshToken) {
    await fetch(`${API_BASE}/api/auth/logout`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    }).catch(() => {});
  }
  clearToken();
}

/** Sign out of every device (bumps the server-side token version). */
export async function logoutEverywhere(): Promise<void> {
  await authFetch(`/api/auth/logout-all`, { method: 'POST' }).catch(() => {});
  clearToken();
}

export interface AuthSession {
  id: number;
  created_at: string | null;
  last_used_at: string | null;
  expires_at: string | null;
  user_agent: string | null;
  ip: string | null;
}

export async function fetchSessions(): Promise<{ sessions: AuthSession[] }> {
  const response = await authFetch(`/api/auth/sessions`);
  if (!response.ok) throw new Error('Failed to fetch sessions');
  return response.json();
}

export async function revokeSession(sessionId: number): Promise<void> {
  const response = await authFetch(`/api/auth/sessions/${sessionId}`, { method: 'DELETE' });
  if (!response.ok) throw new Error('Failed to revoke session');
}

export type DownloadFilter = 'all' | 'active' | 'on_disk';

export type TransferFileState = 'done' | 'downloading' | 'partial' | 'pending' | 'paused' | 'skipped' | 'on_disk';
/** A per-file decision in a folder pull; null = fetch it normally. */
export type FileDecision = 'paused' | 'skipped' | null;

export interface TransferFiles {
  /** live: the running transfer's own plan; vps: rebuilt over SFTP;
   *  local: VPS unreachable, so only what is on the home server. */
  source: 'live' | 'vps' | 'local';
  error: string | null;
  is_dir: boolean;
  files: {
    path: string;
    size: number;
    local_size: number;
    state: TransferFileState;
    /** On the home server, once the file is whole - what the view button plays. */
    local_path: string | null;
  }[];
}

/** Pause, skip or clear files of a folder pull. Clearing one of a pull that
 *  isn't running restarts it (or queues it, with no free slot). */
export async function setTransferFilesStatus(
  downloadId: number, paths: string[], status: FileDecision,
): Promise<{
  file_status: Record<string, 'paused' | 'skipped'>;
  status: string;
  restarted: 'started' | 'waiting' | null;
}> {
  const response = await authFetch(`/api/downloads/${downloadId}/files/status`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paths, status }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || 'Failed to update the file');
  return body;
}

export async function fetchTransferFiles(downloadId: number): Promise<TransferFiles> {
  const response = await authFetch(`/api/downloads/${downloadId}/files`);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || 'Failed to load the file list');
  return body;
}

export interface FetchDownloadsOptions {
  search?: string;
  /** 'on_disk': finished downloads whose file is still on the home server */
  filter?: DownloadFilter;
  sortBy?: SortBy;
  sortOrder?: SortOrder;
  limit?: number;
  offset?: number;
  includeHidden?: boolean;
  author?: string;
}

export async function fetchDownloads(options: FetchDownloadsOptions = {}): Promise<DownloadsResponse> {
  const {
    search,
    filter = 'all',
    sortBy = 'created_at',
    sortOrder = 'desc',
    limit = 30,
    offset = 0,
    includeHidden,
    author,
  } = options;

  const params = new URLSearchParams();
  if (search) params.set('search', search);
  params.set('filter', filter);
  params.set('sort_by', sortBy);
  params.set('sort_order', sortOrder);
  params.set('limit', limit.toString());
  params.set('offset', offset.toString());
  if (includeHidden) params.set('include_hidden', 'true');
  if (author) params.set('author', author);

  const url = `${API_BASE}/api/downloads?${params.toString()}`;
  const response = await authFetch(url);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function fetchAuthors(): Promise<string[]> {
  const response = await authFetch(`/api/authors`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function fetchStats(): Promise<Stats> {
  const response = await authFetch(`/api/stats`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function retryDownload(id: number): Promise<void> {
  const response = await authFetch(`/api/retry`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id }),
  });
  // A retry that quietly fails to restart anything looks exactly like one that
  // worked, so surface the server's reason.
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || 'Failed to restart the download');
  }
}

// --- Download queue --------------------------------------------------------

async function queueRequest(path: string, init: RequestInit = {}): Promise<QueueState> {
  const response = await authFetch(`/api/queue${path}`, init);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || 'Queue request failed');
  return body as QueueState;
}

const jsonInit = (method: string, data: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(data),
});

export const fetchQueue = () => queueRequest('');

/** Change any limit; a per-source `null` removes that source's cap. */
export const setQueueLimits = (limits: Partial<QueueState['limits']>) =>
  queueRequest('/limits', jsonInit('PUT', limits));

/** Running and waiting downloads' message ids, first to run first. A waiting
 *  one moved above a running one takes its slot; `requeued` counts the
 *  running ones sent back to wait. */
export const reorderQueue = (messageIds: string[]) =>
  queueRequest('/reorder', jsonInit('POST', { message_ids: messageIds })) as
    Promise<QueueState & Pick<StopAllResult, 'errors'> & { requeued: number }>;

/** Start one waiting download now, past the limits. */
export const startQueuedNow = (messageId: string) =>
  queueRequest('/start-now', jsonInit('POST', { message_id: messageId }));

/** Stop every running and waiting download. */
export const stopAllDownloads = () =>
  queueRequest('/stop-all', { method: 'POST' }) as Promise<StopAllResult>;

/** Queue every stopped/paused download again; the limits decide how many start. */
export const resumeAllDownloads = () =>
  queueRequest('/resume-all', { method: 'POST' }) as Promise<QueueState & { queued: number }>;

export async function stopDownload(message_id: string): Promise<void> {
  await authFetch(`/api/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message_id }),
  });
}

export async function pauseDownload(message_id: string): Promise<void> {
  await authFetch(`/api/pause`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message_id }),
  });
}

export async function resumeDownload(message_id: string): Promise<void> {
  await authFetch(`/api/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message_id }),
  });
}

export async function deleteDownload(message_id: string, delete_file: boolean = false): Promise<void> {
  await authFetch(`/api/delete`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message_id, delete_file }),
  });
}

// Rename rules
export interface RenameRule {
  id: number;
  name: string | null;
  pattern: string;
  replacement: string;
  enabled: boolean;
  position: number;
  source: string | null;
  stop_on_match: boolean;
}

export type RenameRuleInput = Omit<RenameRule, 'id' | 'position'> & { position?: number };

export interface RenamePreviewRow {
  original: string;
  new: string;
  changed: boolean;
  applied: string[];
}

export interface RenameApplyItem {
  id: number;
  from: string;
  to: string;
  applied: string[];
  source: string | null;
  status: 'would_rename' | 'renamed' | 'missing' | 'failed';
  note?: string;
}

export interface RenameApplyResult {
  dry_run: boolean;
  total: number;
  renamed: number;
  skipped: number;
  failed: number;
  items: RenameApplyItem[];
}

const RULES = '/api/settings/rename-rules';

async function rulesRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authFetch(`${RULES}${path}`, {
    ...init,
    headers: init?.body ? { 'Content-Type': 'application/json' } : {},
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error((data as { error?: string }).error || 'Request failed');
  return data as T;
}

export function fetchRenameRules(): Promise<{ rules: RenameRule[] }> {
  return rulesRequest('');
}

export function createRenameRule(rule: RenameRuleInput): Promise<{ rules: RenameRule[] }> {
  return rulesRequest('', { method: 'POST', body: JSON.stringify(rule) });
}

export function updateRenameRule(id: number, rule: RenameRuleInput): Promise<{ rules: RenameRule[] }> {
  return rulesRequest(`/${id}`, { method: 'PUT', body: JSON.stringify(rule) });
}

export function deleteRenameRule(id: number): Promise<{ rules: RenameRule[] }> {
  return rulesRequest(`/${id}`, { method: 'DELETE' });
}

export function reorderRenameRules(ids: number[]): Promise<{ rules: RenameRule[] }> {
  return rulesRequest('/reorder', { method: 'POST', body: JSON.stringify({ ids }) });
}

/** Preview against real filenames. Pass `rule` to preview an unsaved draft alone. */
export function testRenameRules(rule?: RenameRuleInput | null): Promise<{
  results: RenamePreviewRow[]; changed: number; total: number;
}> {
  return rulesRequest('/test', { method: 'POST', body: JSON.stringify(rule ? { rule } : {}) });
}

export function applyRenameRules(dryRun: boolean): Promise<RenameApplyResult> {
  return rulesRequest('/apply', { method: 'POST', body: JSON.stringify({ dry_run: dryRun }) });
}

export async function checkUrl(url: string): Promise<UrlCheckResult> {
  const response = await authFetch(`/api/url/check`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export interface DownloadOptions {
  url: string;
  format_id?: string;
  title?: string;
  ext?: string;
  filesize?: number;
  resolution?: string;
}

export async function downloadUrl(options: DownloadOptions): Promise<Download | { error: string }> {
  const response = await authFetch(`/api/url/download`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(options),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

// Per-source download specs (mappings) API
export async function fetchMappings(): Promise<SourceMapping[]> {
  const response = await authFetch(`/api/mappings`);
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function createMapping(
  data: { downloaded_from: string; folder?: string | null; quality?: string | null; is_secured?: boolean }
): Promise<SourceMapping | { error: string }> {
  const response = await authFetch(`/api/mappings`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function updateMapping(
  id: number,
  data: Partial<{ downloaded_from: string; folder: string | null; quality: string | null; is_secured: boolean }>
): Promise<SourceMapping | { error: string }> {
  const response = await authFetch(`/api/mappings/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function deleteMapping(id: number): Promise<void> {
  const response = await authFetch(`/api/mappings/${id}`, {
    method: 'DELETE',
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.error || 'Failed to delete mapping');
  }
}

// Cookies API for yt-dlp authentication
export async function fetchCookies(): Promise<string> {
  const response = await authFetch(`/api/settings/cookies`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const data = await response.json();
  return data.cookies || '';
}

export async function saveCookies(cookies: string): Promise<{ status?: string; error?: string }> {
  const response = await authFetch(`/api/settings/cookies`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cookies }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

// VPS connection settings API
// Telegram connection & channels API
export interface TelegramUser {
  id: number;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
  phone: string | null;
  is_bot?: boolean;
}

export interface TelegramChannel {
  id: number;
  title: string;
  torrent_client?: TorrentClient | null;
}

export interface TelegramDialog {
  id: number;
  title: string;
  type: 'channel' | 'group' | 'user';
  username: string | null;
  monitored: boolean;
}

export interface TelegramStatus {
  api_configured?: boolean;
  connected: boolean;
  authorized: boolean;
  awaiting_code: boolean;
  user: TelegramUser | null;
  channels: TelegramChannel[];
  error?: string;
}

export interface TelegramApiConfig {
  configured: boolean;
  api_id: number | null;
  has_hash: boolean;
  source: 'database' | 'env' | null;
  error?: string;
}

async function telegramRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authFetch(`/api/settings/telegram${path}`, {
    ...init,
    headers: {
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
    },
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export function fetchTelegramStatus(): Promise<TelegramStatus> {
  return telegramRequest('/status');
}

export function fetchTelegramApiConfig(): Promise<TelegramApiConfig> {
  return telegramRequest('/api');
}

export function saveTelegramApiConfig(apiId: string, apiHash: string): Promise<TelegramApiConfig & { status?: string }> {
  return telegramRequest('/api', { method: 'POST', body: JSON.stringify({ api_id: apiId, api_hash: apiHash }) });
}

export function sendTelegramCode(phone: string): Promise<{ status?: string; error?: string }> {
  return telegramRequest('/send-code', { method: 'POST', body: JSON.stringify({ phone }) });
}

export function verifyTelegramCode(code: string): Promise<{ status?: string; error?: string }> {
  return telegramRequest('/verify-code', { method: 'POST', body: JSON.stringify({ code }) });
}

export function verifyTelegramPassword(password: string): Promise<{ status?: string; error?: string }> {
  return telegramRequest('/verify-password', { method: 'POST', body: JSON.stringify({ password }) });
}

export function telegramBotLogin(token: string): Promise<{ status?: string; error?: string }> {
  return telegramRequest('/bot-login', { method: 'POST', body: JSON.stringify({ token }) });
}

export function telegramLogout(): Promise<{ status?: string; error?: string }> {
  return telegramRequest('/logout', { method: 'POST', body: JSON.stringify({}) });
}

export function addTelegramChannel(chat: string): Promise<{ channels?: TelegramChannel[]; error?: string }> {
  return telegramRequest('/channels', { method: 'POST', body: JSON.stringify({ chat }) });
}

export function removeTelegramChannel(chatId: number): Promise<{ channels?: TelegramChannel[]; error?: string }> {
  return telegramRequest(`/channels/${chatId}`, { method: 'DELETE' });
}

export function setChannelTorrentClient(chatId: number, client: TorrentClient | null): Promise<{ channels?: TelegramChannel[]; error?: string }> {
  return telegramRequest(`/channels/${chatId}`, { method: 'PATCH', body: JSON.stringify({ torrent_client: client }) });
}

export function fetchTelegramDialogs(): Promise<{ dialogs?: TelegramDialog[]; error?: string }> {
  return telegramRequest('/dialogs');
}

// Users (web logins + Telegram users who interacted with the bot)
export interface AppUser {
  id: number;
  username: string;
  role: 'admin' | 'user';
  telegram_id: string | null;
  display_name: string | null;
  is_web: boolean;
  created_at: string | null;
}

export async function fetchUsers(): Promise<{ users: AppUser[] }> {
  const response = await authFetch(`/api/users`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function syncUsers(): Promise<{ synced?: number; users?: AppUser[]; error?: string }> {
  const response = await authFetch(`/api/users/sync`, {
    method: 'POST',
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function updateUserRole(userId: number, role: 'admin' | 'user'): Promise<{ user?: AppUser; error?: string }> {
  const response = await authFetch(`/api/users/${userId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ role }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

// Bot queries (key -> shell snippet triggered from Telegram)
export interface BotQuery {
  key: string;
  command: string;
}

async function queriesRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authFetch(`/api/settings/queries${path}`, {
    ...init,
    headers: {
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
    },
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export function fetchBotQueries(): Promise<{ queries: BotQuery[] }> {
  return queriesRequest('');
}

export function saveBotQuery(key: string, command: string, originalKey?: string): Promise<{ queries?: BotQuery[]; error?: string }> {
  return queriesRequest('', { method: 'POST', body: JSON.stringify({ key, command, original_key: originalKey }) });
}

export function deleteBotQuery(key: string): Promise<{ queries?: BotQuery[]; error?: string }> {
  return queriesRequest(`/${encodeURIComponent(key)}`, { method: 'DELETE' });
}

export function testBotQuery(command: string): Promise<{ output?: string; error?: string }> {
  return queriesRequest('/test', { method: 'POST', body: JSON.stringify({ command }) });
}

export interface VpsConfig {
  configured: boolean;
  host: string;
  port: number;
  username: string;
  remote_path: string;
  has_password: boolean;
}

export interface VpsConfigInput {
  host: string;
  port: number;
  username: string;
  remote_path: string;
  password?: string;
}

export async function fetchVpsConfig(): Promise<VpsConfig> {
  const response = await authFetch(`/api/settings/vps`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function saveVpsConfig(config: VpsConfigInput): Promise<{ status?: string; configured?: boolean; has_password?: boolean; error?: string }> {
  const response = await authFetch(`/api/settings/vps`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(config),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function testVpsConnection(config: VpsConfigInput): Promise<{ success: boolean; message?: string; error?: string }> {
  const response = await authFetch(`/api/settings/vps/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(config),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function deleteVpsConfig(): Promise<{ status?: string; configured?: boolean; error?: string }> {
  const response = await authFetch(`/api/settings/vps`, {
    method: 'DELETE',
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

/** Seedbox account usage: per-user disk quota + per-client traffic counters. */
export interface VpsClientStats {
  client: TorrentClient;
  downloaded?: number;
  uploaded?: number;
  ratio?: number | null;
  session_downloaded?: number;
  session_uploaded?: number;
  free_space?: number | null;
  error?: string;
}

/** The shared machine, not your account - every tenant's numbers combined. */
export interface VpsServerStats {
  volume: {
    filesystem: string; mount: string;
    total: number; used: number; avail: number; percent: number | null;
  } | null;
  load: {
    load1: number; load5: number; load15: number;
    cores: number; percent: number | null;
  } | null;
  net: {
    iface: string;
    rx_bytes: number; tx_bytes: number;
    /** Bytes/sec, derived from the delta between two polls; absent on the first. */
    rx_rate?: number; tx_rate?: number;
    /** Seconds the rate was averaged over. */
    window?: number;
  } | null;
}

export interface VpsUsage {
  host: string | null;
  disk: {
    used: number;
    limit: number;
    percent: number | null;
    filesystem: string;
    /** 'quota' = the per-account limit; 'df' = the shared volume (a fallback). */
    source: 'quota' | 'df';
  } | null;
  disk_error?: string;
  clients: VpsClientStats[];
  traffic: { downloaded: number; uploaded: number };
  server: VpsServerStats | null;
  cached_at: number;
}

export async function fetchVpsUsage(refresh = false): Promise<VpsUsage> {
  const response = await authFetch(`/api/vps/usage${refresh ? '?refresh=1' : ''}`);
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

// Torrent client (Transmission on the VPS) API
export type TorrentClient = 'transmission' | 'qbittorrent';

export interface TorrentClientConfig {
  configured: boolean;
  url: string;
  username: string;
  has_password: boolean;
  download_dir: string;
  incomplete_dir: string;
  local_dir: string;
  /** Stop a torrent seeding as soon as its download finishes. */
  stop_on_complete: boolean;
  /** Pull a torrent to DownLee on its own once it finishes on the VPS. */
  auto_pull: boolean;
  /** Left out of the VPS tabs and the add dialog unless secured items are shown. */
  hidden: boolean;
}

export interface TorrentConfig {
  transmission: TorrentClientConfig;
  qbittorrent: TorrentClientConfig;
  telegram_default: TorrentClient | null;
}

export async function fetchTorrentConfig(): Promise<TorrentConfig> {
  const response = await authFetch(`/api/settings/torrent`);
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function saveTorrentConfig(
  client: TorrentClient,
  config: { url: string; username: string; password?: string; download_dir?: string; incomplete_dir?: string; local_dir?: string }
): Promise<{ status?: string; configured?: boolean; url?: string; has_password?: boolean; download_dir?: string; incomplete_dir?: string; local_dir?: string; warning?: string | null; error?: string }> {
  const response = await authFetch(`/api/settings/torrent`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, ...config }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

/** Flip 'stop seeding when complete' for one client without resaving its config. */
export async function setStopOnComplete(
  client: TorrentClient, enabled: boolean
): Promise<{ status?: string; stop_on_complete?: boolean; error?: string }> {
  const response = await authFetch(`/api/settings/torrent/stop-on-complete`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, enabled }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

/** Flip 'pull to DownLee when complete' for one client without resaving its config. */
export async function setAutoPull(
  client: TorrentClient, enabled: boolean
): Promise<{ status?: string; auto_pull?: boolean; error?: string }> {
  const response = await authFetch(`/api/settings/torrent/auto-pull`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, enabled }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

/** Hide/unhide one client from the default view without resaving its config. */
export async function setTorrentHidden(
  client: TorrentClient, hidden: boolean
): Promise<{ status?: string; hidden?: boolean; error?: string }> {
  const response = await authFetch(`/api/settings/torrent/hidden`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, hidden }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function deleteTorrentConfig(client: TorrentClient): Promise<{ status?: string; error?: string }> {
  const response = await authFetch(`/api/settings/torrent?client=${client}`, {
    method: 'DELETE',
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function testTorrentConnection(
  client: TorrentClient,
  config: { url: string; username: string; password?: string }
): Promise<{ success: boolean; message?: string; error?: string }> {
  const response = await authFetch(`/api/settings/torrent/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, ...config }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function setTelegramDefault(client: TorrentClient | null): Promise<{ status?: string; telegram_default?: TorrentClient | null; error?: string }> {
  const response = await authFetch(`/api/settings/torrent/telegram-default`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export interface TorrentStatus {
  id: number;
  name: string;
  hash: string;
  /** 'completed' = finished and not seeding; 'stopped' = paused mid-download. */
  status: 'stopped' | 'completed' | 'check-wait' | 'checking' | 'download-wait' | 'downloading' | 'seed-wait' | 'seeding' | 'unknown';
  percent_done: number;
  rate_download: number;
  rate_upload: number;
  total_size: number;
  eta: number | null;
  download_dir: string;
  /** Where the files really are on the VPS. Pull from this, not
   *  `${download_dir}/${name}`: in qBittorrent the name is a label that can
   *  differ from the folder on disk. */
  content_path: string | null;
  error: string | null;
  peers_connected: number;
  seeds_connected: number;
  leeches_connected: number;
  seeds_total: number | null;
  leeches_total: number | null;
  added_date: number;
  /** Running ahead of the client's queue. null = Transmission, which has no
   *  persistent forced flag, so "not forced" can't be claimed either way. */
  force_start: boolean | null;
  /** The VPS->DownLee transfer that already pulled this torrent, if any.
   *  `on_disk` (id null): no transfer record, but every byte is already on the
   *  home server - e.g. its files were pulled one by one. */
  downlee: { id: number | null; message_id: string | null; status: string | null; progress: number; on_disk?: boolean } | null;
}

export interface TorrentFile {
  index: number;
  /** As the client reports it - includes the torrent's own top folder. */
  path: string;
  size: number;
  downloaded: number;
  percent_done: number;
  wanted: boolean;
  priority: 'skip' | 'low' | 'normal' | 'high' | 'max';
  /** This file's own VPS->DownLee pull, if one was started for it. */
  downlee?: TorrentStatus['downlee'];
}

export type TorrentFilePriority = TorrentFile['priority'];

export interface TorrentDetails {
  torrent: TorrentStatus;
  files: TorrentFile[];
  /** The levels this client can set, lowest first ('skip' = don't download). */
  priorities: TorrentFilePriority[];
  /** Renaming the torrent renames its folder on the VPS (Transmission, where
   *  the name *is* the top folder) rather than just its label (qBittorrent). */
  rename_renames_folder: boolean;
  info: {
    ratio: number | null;
    uploaded: number;
    downloaded: number;
    /** Unix seconds, or null when the client doesn't know. */
    added_date: number | null;
    done_date: number | null;
    comment: string | null;
    private: boolean;
    piece_size: number | null;
    piece_count: number | null;
    trackers: { host: string; seeds: number | null; leeches: number | null; message: string | null }[];
  };
}

export async function fetchTorrentDetails(client: TorrentClient, hash: string): Promise<TorrentDetails> {
  const response = await authFetch(`/api/torrent/details?client=${client}&hash=${encodeURIComponent(hash)}`);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || 'Failed to load the torrent');
  return body as TorrentDetails;
}

/** Rename one file (`path` = its full path from details) on the VPS, or with
 *  no path the torrent itself. */
export async function renameTorrent(client: TorrentClient, hash: string, name: string, path?: string): Promise<void> {
  const response = await authFetch('/api/torrent/rename', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, hash, name, path }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || 'Rename failed');
  }
}

/** Skip files, or download them at a priority (one of details' `priorities`). */
export async function setTorrentFilePriority(
  client: TorrentClient, hash: string, indices: number[], priority: TorrentFilePriority,
): Promise<void> {
  const response = await authFetch('/api/torrent/files/priority', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, hash, indices, priority }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || 'Failed to change the file priority');
  }
}

/** Pull single files of a finished torrent to DownLee, each as its own VPS download. */
export async function downloadTorrentFiles(
  client: TorrentClient, hash: string, indices: number[],
): Promise<{
  started: { index: number; id: number; message_id: string }[];
  /** Already whole on the home server - not pulled again. */
  skipped: { index: number }[];
  errors: { index: number; error: string }[];
}> {
  const response = await authFetch('/api/torrent/files/download', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, hash, indices }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok && !body.errors) throw new Error(body.error || 'Failed to start the download to DownLee');
  return { started: body.started ?? [], skipped: body.skipped ?? [], errors: body.errors ?? [] };
}

export async function fetchTorrentList(client: TorrentClient): Promise<{ configured: boolean; torrents?: TorrentStatus[]; error?: string }> {
  const response = await authFetch(`/api/torrent/list?client=${client}`);
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

/** 'force-start' jumps the client's own download queue. */
export type TorrentActionName = 'start' | 'force-start' | 'stop' | 'remove' | 'verify';

export async function torrentAction(
  client: TorrentClient, action: TorrentActionName, hashes: string[], deleteData = false
): Promise<{ status?: string; error?: string }> {
  const response = await authFetch(`/api/torrent/action`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client, action, hashes, delete_data: deleteData }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function addTorrent(
  magnet: string, client: TorrentClient, downloadDir?: string | null
): Promise<{ status?: 'added' | 'duplicate'; name?: string; hash?: string; error?: string }> {
  const response = await authFetch(`/api/torrent/add`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ magnet, client, download_dir: downloadDir ?? null }),
  });
  if (response.status === 401) { clearToken(); window.location.reload(); }
  return response.json();
}

export async function addTorrentFile(
  file: File, client: TorrentClient, downloadDir?: string | null
): Promise<{ status?: 'added' | 'duplicate'; name?: string; hash?: string; error?: string }> {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('client', client);
  if (downloadDir) fd.append('download_dir', downloadDir);
  // No Content-Type header: the browser sets the multipart boundary itself.
  const response = await authFetch(`/api/torrent/add-file`, {
    method: 'POST',
    body: fd,
  });
  return response.json();
}

export interface VpsBrowseEntry {
  name: string;
  path: string;
  is_dir: boolean;
}

export interface VpsBrowseResult {
  path?: string;
  parent?: string | null;
  entries?: VpsBrowseEntry[];
  error?: string;
}

export async function browseVps(path?: string): Promise<VpsBrowseResult> {
  const response = await authFetch(`/api/settings/vps/browse`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: path ?? '' }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

/** Browse directories on the local (home server) filesystem. Mirrors browseVps. */
export async function browseLocal(path?: string): Promise<VpsBrowseResult> {
  const response = await authFetch(`/api/settings/local/browse`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: path ?? '' }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export interface VpsWatchFolder {
  id: number;
  path: string;
  host: string | null;
  port: number | null;
  username: string | null;
  auto_sync: boolean;
  folder: string | null;       // local destination folder for this watched folder
  is_secured: boolean;         // hide downloads from this folder in the default view
  active?: boolean;
  created_at: string | null;
}

export async function fetchVpsFolders(): Promise<VpsWatchFolder[]> {
  const response = await authFetch(`/api/settings/vps/folders`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const data = await response.json();
  return data.folders || [];
}

export async function addVpsFolders(paths: string[]): Promise<VpsWatchFolder[]> {
  const response = await authFetch(`/api/settings/vps/folders`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paths }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const data = await response.json();
  return data.folders || [];
}

/** Downloads that are hidden now and would show in the default listing once
 *  this watched folder is removed. */
export interface VpsFolderUnhideImpact {
  count: number;
  sample: string[];
}

export async function fetchVpsFolderDeleteImpact(id: number): Promise<VpsFolderUnhideImpact> {
  const response = await authFetch(`/api/settings/vps/folders/${id}/delete-impact`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Failed to check folder');
  return data;
}

export async function deleteVpsFolder(id: number, confirmUnhide = false): Promise<VpsWatchFolder[]> {
  const qs = confirmUnhide ? '?confirm_unhide=1' : '';
  const response = await authFetch(`/api/settings/vps/folders/${id}${qs}`, {
    method: 'DELETE',
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Failed to remove folder');
  return data.folders || [];
}

export async function updateVpsFolder(
  id: number,
  data: Partial<{ auto_sync: boolean; folder: string | null; is_secured: boolean }>
): Promise<VpsWatchFolder[]> {
  const response = await authFetch(`/api/settings/vps/folders/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const result = await response.json();
  return result.folders || [];
}

// VPS file listing (live, non-recursive contents of watched folders)
export interface VpsFileEntry {
  name: string;
  path: string;
  folder: string;
  is_dir: boolean;
  size: number;
  modified: string | null;
  downloaded: boolean;
  message_id?: string;
  status?: string;
}

export interface VpsFolderGroup {
  path: string;
  auto_sync: boolean;
  active: boolean;
  host?: string | null;
  username?: string | null;
  error?: string;
  entries: VpsFileEntry[];
}

export async function fetchVpsFiles(includeHidden = false): Promise<VpsFolderGroup[]> {
  const response = await authFetch(`/api/vps/files${includeHidden ? '?include_hidden=true' : ''}`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const data = await response.json();
  return data.folders || [];
}

export async function downloadVpsFile(path: string, size?: number, client?: TorrentClient): Promise<{ error?: string; id?: number; message_id?: string }> {
  const response = await authFetch(`/api/vps/download`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path, size: size ?? 0, ...(client ? { client } : {}) }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function deleteVpsRemote(path: string): Promise<{ status?: string; error?: string }> {
  const response = await authFetch(`/api/vps/delete-remote`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path }),
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

// Analytics API
export async function fetchAnalytics(days: number = 30, groupBy: 'day' | 'hour' = 'day', includeDeleted: boolean = false): Promise<AnalyticsData> {
  const params = new URLSearchParams();
  params.set('days', days.toString());
  params.set('group_by', groupBy);
  if (includeDeleted) params.set('include_deleted', 'true');

  const response = await authFetch(`/api/analytics?${params.toString()}`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

// Video playback API
export interface VideoCheckResult {
  exists: boolean;
  /** What is actually on disk: a playable video, a folder, or some other file. */
  kind?: 'video' | 'dir' | 'file';
  path?: string;
  /** Containing folder (files only) - where the explorer opens. */
  parent?: string;
  size?: number;
  name?: string;
  error?: string;
}

export async function checkVideoFile(downloadId: number): Promise<VideoCheckResult> {
  const response = await authFetch(`/api/video/check/${downloadId}`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

// Jobs API
export interface SyncThumbnailsResult {
  generated: number;
  skipped: number;
  orphan_deleted: number;
  db_count_fixed: number;
  meta_extracted: number;
  no_duration: number;
  not_video: number;
  failed: number;
  /** File-explorer thumbnail cache sweep (sources deleted or replaced; moved ones follow their file). */
  explorer_pruned: number;
  explorer_kept: number;
  explorer_freed: number;
  /** Old path-keyed previews renamed to their content key (kept, not rebuilt). */
  explorer_migrated?: number;
}

export interface CheckFilesResult {
  checked: number;
  present: number;
  missing: number;
  /** Flipped to deleted: the flag said present, the disk said gone. */
  marked_missing: number;
  /** Flipped back: flagged deleted, but the file is there. */
  restored: number;
  error?: string;
}

export async function checkFiles(): Promise<CheckFilesResult> {
  const response = await authFetch(`/api/jobs/check-files`, { method: 'POST' });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok || body.error) throw new Error(body.error || 'Failed to check files');
  return body;
}

/** Monday = 0 ... Sunday = 6, matching the backend's datetime.weekday(). */
export interface JobSchedule {
  enabled: boolean;
  time: string;           // 'HH:MM', server local time
  days: number[];
  last_run: string | null;
  last_status: 'ok' | 'error' | null;
  last_summary: string | null;
  next_run: string | null;
}

export interface JobSchedulesResponse {
  jobs: { id: string; label: string }[];
  schedules: Record<string, JobSchedule>;
  tz: string | null;
  server_time: string;
}

export async function fetchJobSchedules(): Promise<JobSchedulesResponse> {
  const response = await authFetch(`/api/jobs/schedules`);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error((data as { error?: string }).error || 'Failed to load schedules');
  return data as JobSchedulesResponse;
}

export async function saveJobSchedule(
  jobId: string,
  update: { enabled?: boolean; time?: string; days?: number[] },
): Promise<JobSchedule> {
  const response = await authFetch(`/api/jobs/schedules/${jobId}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(update),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error((data as { error?: string }).error || 'Failed to save schedule');
  return (data as { schedule: JobSchedule }).schedule;
}

export async function syncThumbnails(): Promise<SyncThumbnailsResult> {
  const response = await authFetch(`/api/jobs/sync-thumbnails`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function getYtdlpVersion(): Promise<{ version: string | null; error?: string }> {
  const response = await authFetch(`/api/jobs/ytdlp-version`);
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

export async function upgradeYtdlp(): Promise<{ old_version?: string; new_version?: string; upgraded?: boolean; error?: string }> {
  const response = await authFetch(`/api/jobs/ytdlp-upgrade`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
  });
  if (response.status === 401) {
    clearToken();
    window.location.reload();
  }
  return response.json();
}

// --- Media tokens -----------------------------------------------------------
//
// <video> and <img> can't send an Authorization header, so their URLs carry a
// token in the query string. That is a separate, narrowly scoped token: valid
// only on the streaming/thumbnail routes and with its own expiry, so the API
// access token never lands in a URL, browser history or a proxy log.

let mediaTokenInFlight: Promise<string | null> | null = null;

/** Re-mint this long before the media token's own expiry. */
const MEDIA_TOKEN_MARGIN_MS = 10 * 60 * 1000;

/** `exp` of a JWT in ms, or null if it can't be read. */
export function jwtExpiryMs(token: string): number | null {
  try {
    const part = token.split('.')[1];
    if (!part) return null;
    const json = atob(part.replace(/-/g, '+').replace(/_/g, '/'));
    const exp = JSON.parse(json)?.exp;
    return typeof exp === 'number' ? exp * 1000 : null;
  } catch {
    return null;
  }
}

/** True when a token is missing, unreadable, or inside `marginMs` of expiry. */
export function mediaTokenStale(token: string | null, now = Date.now(), marginMs = 0): boolean {
  if (!token) return true;
  const exp = jwtExpiryMs(token);
  return exp === null || exp - marginMs <= now;
}

export function getMediaToken(): string | null {
  const token = localStorage.getItem(MEDIA_TOKEN_KEY);
  // An expired token is no better than none - the server 401s both.
  return token && !mediaTokenStale(token) ? token : null;
}

/** Mint (or reuse) the media token. Call before rendering media URLs. */
export async function ensureMediaToken(force = false): Promise<string | null> {
  if (!force) {
    const cached = localStorage.getItem(MEDIA_TOKEN_KEY);
    if (!mediaTokenStale(cached, Date.now(), MEDIA_TOKEN_MARGIN_MS)) return cached;
  }
  if (mediaTokenInFlight) return mediaTokenInFlight;

  mediaTokenInFlight = (async () => {
    try {
      const response = await authFetch(`/api/auth/media-token`);
      if (!response.ok) return null;
      const data = await response.json();
      if (!data.media_token) return null;
      localStorage.setItem(MEDIA_TOKEN_KEY, data.media_token);
      return data.media_token as string;
    } catch {
      return null;
    } finally {
      setTimeout(() => { mediaTokenInFlight = null; }, 0);
    }
  })();

  return mediaTokenInFlight;
}

/**
 * Keep the media token fresh for as long as the app is open: re-check every
 * minute and whenever the tab comes back (a phone suspends timers in the
 * background, so the interval alone can wake up long past the expiry).
 * Returns a stop function.
 */
export function startMediaTokenKeeper(): () => void {
  const check = () => { void ensureMediaToken(); };
  const onVisible = () => { if (document.visibilityState === 'visible') check(); };
  check();
  const timer = window.setInterval(check, 60 * 1000);
  document.addEventListener('visibilitychange', onVisible);
  window.addEventListener('focus', check);
  return () => {
    window.clearInterval(timer);
    document.removeEventListener('visibilitychange', onVisible);
    window.removeEventListener('focus', check);
  };
}

export function getVideoStreamUrl(downloadId: number): string {
  return `${API_BASE}/api/video/stream/${downloadId}?token=${getMediaToken() ?? ''}`;
}

export function getThumbUrl(downloadId: number, filename: string): string {
  return `${API_BASE}/api/thumbs/${downloadId}/${filename}?token=${getMediaToken() ?? ''}`;
}

