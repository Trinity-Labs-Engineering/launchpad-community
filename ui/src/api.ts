import type { AssetLibraryResponse, AudioLibraryResponse, ApiResult, CatalogPayload, FileCategory, FileListing, FootswitchRuntimeEvent, FootswitchStatus, HoustonLoadingStatus, IpAddressResponse, PackageEntry, RecoveryStatus, StorageArchivesResponse, StorageArchive, StorageReport, SystemPowerAction, SystemPowerStatus, SystemTemperatureStatus, UpdateResponse, UsbTransferResponse, WebsiteOpenResult, WifiSnapshot, WifiStatus } from './types';

export class ApiRequestError extends Error {
  readonly status: number;
  readonly payload: Record<string, unknown>;

  constructor(message: string, status: number, payload: Record<string, unknown>) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.payload = payload;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function optionalNumber(value: unknown): number | undefined {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : undefined;
}

function optionalString(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined;
}

function normaliseFootswitchRuntimeEvent(value: unknown): FootswitchRuntimeEvent | null {
  if (!isRecord(value)) {
    return null;
  }

  const switchId = optionalNumber(value.switchId ?? value.switch);
  if (!Number.isInteger(switchId) || !switchId || switchId < 1 || switchId > 5) {
    return null;
  }

  const rawAction = optionalString(value.action);
  const action = (rawAction || (value.pressed ? 'PRESS' : 'RELEASE')).toUpperCase();
  const pressed = typeof value.pressed === 'boolean' ? value.pressed : action === 'PRESS';

  return {
    sequence: optionalNumber(value.sequence),
    switchId,
    switch: optionalNumber(value.switch) ?? switchId,
    name: optionalString(value.name) ?? `FSW${switchId}`,
    action,
    pressed,
    edge: optionalString(value.edge) ?? action,
    line: optionalString(value.line),
    key: optionalString(value.key) ?? String(switchId),
    timestamp: optionalNumber(value.timestamp),
  };
}

async function requestJson<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(window.parent !== window && new URLSearchParams(window.location.search).has('device') ? { 'X-Artemis-Device-View': 'houston' } : {}),
      ...(options?.headers ?? {}),
    },
  });
  const payload = (await response.json().catch(() => ({}))) as T & { message?: string };
  if (!response.ok) {
    throw new ApiRequestError(
      payload.message || `Request failed: ${response.status}`,
      response.status,
      isRecord(payload) ? payload : {},
    );
  }
  return payload;
}

export function fetchPackages(signal: AbortSignal) {
  return requestJson<{ packages: PackageEntry[] }>('/api/packages', { signal });
}

export function fetchCatalog() {
  return requestJson<CatalogPayload>('/api/catalog');
}

export function appAction(appId: string, action: 'launch' | 'install' | 'update' | 'uninstall') {
  return requestJson<ApiResult>(`/api/apps/${encodeURIComponent(appId)}/${action}`, { method: 'POST' });
}

export function fetchHoustonLoadingStatus() {
  return requestJson<HoustonLoadingStatus>('/api/apps/houston/loading-status');
}

export function openWebsite(websiteId: string) {
  return requestJson<WebsiteOpenResult>(`/api/websites/${encodeURIComponent(websiteId)}/open`, { method: 'POST' });
}

export function fetchWifiStatus(signal: AbortSignal) {
  return requestJson<WifiStatus>('/api/wifi/status', { signal });
}

export function fetchWifi() {
  return requestJson<WifiSnapshot>('/api/wifi');
}

export function refreshWifiIpAddress() {
  return requestJson<IpAddressResponse>('/api/wifi/ip');
}

export function fetchSystemTemperature() {
  return requestJson<SystemTemperatureStatus>('/api/system/temperature');
}

export type NamMode = 'legacy' | 'single' | 'lite';
export function fetchNamMode() {
  return requestJson<{ mode: NamMode }>('/api/system/nam-mode');
}
export function setNamMode(mode: NamMode) {
  return requestJson<{ mode: NamMode }>('/api/system/nam-mode', { method: 'POST', body: JSON.stringify({ mode }) });
}

export type AudioBufferStatus = {
  available: boolean;
  activeFrames: number | null;
  selectedFrames: number;
  restartRequired: boolean;
};
export function fetchAudioBuffer() {
  return requestJson<AudioBufferStatus>('/api/system/audio-buffer');
}
export async function setAudioBuffer(frames: 32 | 64) {
  const status = await requestJson<AudioBufferStatus>('/api/system/audio-buffer', { method: 'POST', body: JSON.stringify({ frames }) });
  if (!status.available || status.activeFrames !== frames || status.selectedFrames !== frames) {
    throw new Error(`Unable to confirm the ${frames}-frame JACK buffer.`);
  }
  return status;
}

export function connectWifi(ssid: string, password: string) {
  return requestJson<ApiResult>('/api/wifi/connect', {
    method: 'POST',
    body: JSON.stringify({ ssid, password }),
  });
}

export function disconnectWifi() {
  return requestJson<ApiResult>('/api/wifi/disconnect', { method: 'POST' });
}

export function openWifiPortal() {
  return requestJson<ApiResult>('/api/wifi/portal', { method: 'POST' });
}

export function forgetWifi(ssid: string) {
  return requestJson<ApiResult>('/api/wifi/forget', {
    method: 'POST',
    body: JSON.stringify({ ssid }),
  });
}

export function fetchFiles(category: FileCategory, path = '') {
  const query = new URLSearchParams({ category });
  if (path) {
    query.set('path', path);
  }
  return requestJson<FileListing>(`/api/files?${query.toString()}`);
}

export function fetchStorageReport(signal?: AbortSignal) {
  return requestJson<StorageReport>('/api/files/storage', { signal });
}

export function fetchStorageArchives() {
  return requestJson<StorageArchivesResponse>('/api/storage/archives');
}

export function createStorageArchive(name: string) {
  return requestJson<ApiResult & { archive: StorageArchive }>('/api/storage/archive', {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
}

export function renameStorageArchive(archive: string, name: string) {
  return requestJson<ApiResult & { archive: StorageArchive }>('/api/storage/archive/rename', {
    method: 'POST',
    body: JSON.stringify({ archive, name }),
  });
}

export function deleteStorageArchives(archives: string[]) {
  return requestJson<ApiResult>('/api/storage/archive/delete', {
    method: 'POST',
    body: JSON.stringify({ archives }),
  });
}

export function restoreStorageArchive(archive: string, mode: 'restore' | 'merge' | 'inspect' = 'restore', flatten = false) {
  return requestJson<ApiResult & { archive: { requiresFlatten: boolean; legacyCount: number; skippedPresets?: { name: string; reason: string }[] } }>('/api/storage/restore', {
    method: 'POST',
    body: JSON.stringify({ archive, mode, flatten }),
  });
}

export function deleteHoustonData() {
  return requestJson<ApiResult>('/api/storage/delete-houston-data', { method: 'POST' });
}

export function factoryResetStorage() {
  return requestJson<ApiResult>('/api/storage/factory-reset', { method: 'POST' });
}

export function createFileDirectory(category: FileCategory, directory: string, name: string) {
  return requestJson<ApiResult>('/api/files/mkdir', {
    method: 'POST',
    body: JSON.stringify({ category, directory, name }),
  });
}

export function renameFileEntry(category: FileCategory, path: string, name: string) {
  return requestJson<ApiResult>('/api/files/rename', {
    method: 'POST',
    body: JSON.stringify({ category, path, name }),
  });
}

export function moveFileEntry(category: FileCategory, path: string, targetDirectory: string) {
  return requestJson<ApiResult>('/api/files/move', {
    method: 'POST',
    body: JSON.stringify({ category, path, targetDirectory }),
  });
}

export function deleteFileEntry(category: FileCategory, path: string) {
  return deleteFileEntries(category, [path]);
}

export function deleteFileEntries(
  category: FileCategory,
  paths: string[],
  confirmReferenced = false,
) {
  return requestJson<ApiResult>('/api/files/delete', {
    method: 'POST',
    body: JSON.stringify({ category, paths, confirmReferenced }),
  });
}

export function emptyFileTrash() {
  return requestJson<ApiResult>('/api/files/trash/empty', { method: 'POST' });
}

export function fetchUsbTransfer() {
  return requestJson<UsbTransferResponse>('/api/usb-transfer');
}

export function setUsbTransferEnabled(enabled: boolean) {
  return requestJson<UsbTransferResponse>(`/api/usb-transfer/${enabled ? 'enable' : 'disable'}`, { method: 'POST' });
}

export function installUpdateBundle(path: string) {
  return requestJson<UpdateResponse>('/api/updates/install', {
    method: 'POST',
    body: JSON.stringify({ path }),
  });
}

export function fetchUpdateStatus() {
  return requestJson<UpdateResponse>('/api/updates/status');
}

export function retryUpdateBundle() {
  return requestJson<UpdateResponse>('/api/updates/retry', { method: 'POST' });
}

export function startSoftUpdate() {
  return requestJson<UpdateResponse>('/api/updates/soft', { method: 'POST' });
}

export function flashFirmware() {
  return requestJson<UpdateResponse>('/api/updates/firmware/flash', { method: 'POST' });
}

export function claimReleaseNotes() {
  return requestJson<{ release: UpdateResponse['update']['release'] }>('/api/updates/release-notes/claim', { method: 'POST' });
}

export function dismissReleaseNotes() {
  return requestJson<UpdateResponse>('/api/updates/release-notes/dismiss', { method: 'POST' });
}

export function requestUpdateReboot() {
  return requestJson<UpdateResponse>('/api/system/reboot', { method: 'POST' });
}

export function fetchSystemPowerStatus() {
  return requestJson<SystemPowerStatus>('/api/system/power');
}

export function requestSystemPower(action: SystemPowerAction) {
  return requestJson<SystemPowerStatus>('/api/system/power', {
    method: 'POST',
    body: JSON.stringify({ action }),
  });
}

export function reportUiReady(instanceId: string) {
  return requestJson<ApiResult & { page?: 'system' }>('/api/ui/ready', {
    method: 'POST',
    body: JSON.stringify({ instanceId }),
    signal: AbortSignal.timeout(3000),
  });
}

export function reportRuntimeHeartbeat(runtime: 'launchpad', instanceId: string) {
  return requestJson<ApiResult & { page?: 'system' }>('/api/recovery/heartbeat', {
    method: 'POST',
    body: JSON.stringify({ runtime, instanceId }),
    signal: AbortSignal.timeout(3000),
  });
}

export function fetchRecoveryStatus() {
  return requestJson<RecoveryStatus>('/api/recovery/status');
}

export function dismissCrashReport(reportId: string) {
  return requestJson<ApiResult>('/api/recovery/dismiss', {
    method: 'POST',
    body: JSON.stringify({ reportId }),
  });
}

export function fetchFootswitchStatus() {
  return requestJson<{ ok: boolean; footswitch: FootswitchStatus }>('/api/footswitch/status');
}

export function setFootswitchUartEnabled(enabled: boolean) {
  return requestJson<ApiResult & { footswitch: FootswitchStatus }>('/api/footswitch/uart', {
    method: 'POST',
    body: JSON.stringify({ enabled }),
  });
}

export function subscribeFootswitchEvents(handler: (event: FootswitchRuntimeEvent) => void) {
  if (typeof EventSource === 'undefined') {
    return () => {};
  }

  const source = new EventSource('/api/footswitch/events');
  const handleMessage = (event: Event) => {
    const message = event as MessageEvent<string>;
    let parsed: unknown;
    try {
      parsed = JSON.parse(message.data);
    } catch {
      return;
    }

    const payload = isRecord(parsed) && 'params' in parsed ? parsed.params : parsed;
    const footswitchEvent = normaliseFootswitchRuntimeEvent(payload);
    if (footswitchEvent) {
      handler(footswitchEvent);
    }
  };

  source.addEventListener('footswitch', handleMessage);
  source.onmessage = (event) => handleMessage(event);

  return () => {
    source.removeEventListener('footswitch', handleMessage);
    source.onmessage = null;
    source.close();
  };
}

export function fetchAudioLibrary() {
  return requestJson<AudioLibraryResponse>('/api/files/audio-library');
}

export function fetchAssetLibrary(kind: 'nam' | 'ir') {
  return requestJson<AssetLibraryResponse>(`/api/files/asset-library?kind=${kind}`);
}

export function fetchOnlineUpdate() {
  return requestJson<{ ok: boolean; online: import('./types').OnlineUpdateStatus }>('/api/updates/online');
}
export function onlineUpdateAction(action: 'check' | 'download' | 'cancel') {
  return requestJson<{ ok: boolean; online: import('./types').OnlineUpdateStatus }>(`/api/updates/online/${action}`, { method: 'POST' });
}

export type SavedBundle = { path: string; name: string; size: number };

export function fetchSavedBundles(previousPath: string) {
  return requestJson<ApiResult & { bundles: SavedBundle[] }>('/api/updates/bundles', {
    method: 'POST',
    body: JSON.stringify({ previousPath }),
  });
}

export type LedWhiteBalance = { red: number; green: number; blue: number };
export interface LedProfile {
  paletteMode?: 'direct' | 'accessible' | 'greyscale';
  palette: string[];
  whiteBalance: LedWhiteBalance;
  colors: Record<string, LedWhiteBalance>;
}
export interface LedCalibration extends LedProfile {
  defaults: LedProfile;
  profiles: Record<string, LedProfile>;
  activeProfile: string;
}
export function fetchLedCalibration() {
  return requestJson<LedCalibration>('/api/system/led-calibration');
}
export function updateLedCalibration(action: 'preview' | 'save' | 'cancel' | 'save-palette', profile?: LedProfile, pattern: 'white' | 'palette' = 'palette', profileName?: string) {
  return requestJson<{ ok: boolean }>('/api/system/led-calibration', {
    method: 'POST', body: JSON.stringify({
      action, pattern, profileName, paletteMode: profile?.paletteMode, palette: profile?.palette,
      whiteBalance: profile?.whiteBalance, colors: profile?.colors,
    }),
  });
}

export type SshStatus = { passwordConfigured?: boolean; available: boolean; enabled: boolean; disabledOnBoot?: boolean; mode: string; hostname?: string; username?: string; minimumPasswordLength?: number; message?: string };
export function fetchSshStatus() { return requestJson<{ ok: boolean; ssh: SshStatus }>('/api/system/ssh'); }
export function changeSshAccess(action: 'enable' | 'disable' | 'setup-password', password = '') {
  return requestJson<{ ok: boolean; ssh: SshStatus }>(`/api/system/ssh/${action}`, { method: 'POST', body: JSON.stringify({ password }) });
}

export type SampleEntry = { name: string; modifiedAt: string };
export function fetchSamples(copy = false) {
  return requestJson<{ entries: SampleEntry[]; message: string; errors: string[] }>(
    copy ? '/api/files/samples/import' : '/api/files/samples',
    copy ? { method: 'POST', body: '{}' } : undefined,
  );
}

export function recoveryAction(action: 'inspect' | 'rollback' | 'browser' | 'rebuild', target?: string) {
  return requestJson<{ current?: string; target?: string; version?: string; message?: string }>(
    '/api/updates/recovery', { method: 'POST', body: JSON.stringify({ action, target, confirmed: action !== 'inspect' }) });
}
