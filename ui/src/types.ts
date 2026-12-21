import type { ReleaseNotes } from './ReleaseNotesDialog';

export interface AppSpec {
  appId: string;
  version?: string;
  title: string;
  description: string;
  iconLetter: string;
  iconPrimary: string;
  iconAccent: string;
  standard: boolean;
  uninstallSupported?: boolean;
  installed: boolean;
  installNote: string;
}

export interface WebsiteSpec {
  websiteId: string;
  title: string;
  description: string;
  url: string;
  iconLetter: string;
  iconPrimary: string;
  iconAccent: string;
}

export interface CatalogPayload {
  version: string;
  instanceId: string;
  ipAddress?: string;
  osVersion?: string | null;
  buildHash?: string | null;
  footswitch?: FootswitchStatus | null;
  apps: AppSpec[];
  installerApps: AppSpec[];
  websites: WebsiteSpec[];
}

export interface ApiResult {
  ok: boolean;
  message?: string;
  catalog?: CatalogPayload;
}

export interface HoustonLoadingStatus {
  ok: boolean;
  available: boolean;
  title: string;
  message: string;
  detail: string;
  completed: number;
  total: number;
  progress: number;
  dismissed: boolean;
  updatedAt?: number;
}

export interface IpAddressResponse extends ApiResult {
  ipAddress: string;
}

export type SystemPowerAction = 'shutdown' | 'restart' | 'restart-kiosk';

export interface SystemPowerStatus extends ApiResult {
  action: SystemPowerAction | '';
  state: 'idle' | 'running' | 'error' | string;
  message: string;
  isRunning: boolean;
}

export type FileCategory = 'data' | 'downloads' | 'imports' | 'recordings' | 'updates';

export interface UsbTransferStatus {
  available: boolean;
  installed?: boolean;
  mode: 'local' | 'usb' | 'unavailable';
  localMounted: boolean;
  hostConnected: boolean;
  mountPoint: string;
  backingFile: string;
  message: string;
}

export interface FileEntry {
  name: string;
  path: string;
  kind: 'file' | 'directory' | 'recording';
  size: number;
  modifiedAt: string;
  updateBundle?: boolean;
  presetUsages?: Array<{
    name: string;
    path: string;
  }>;
}

export interface FileListing extends ApiResult {
  category: FileCategory;
  path: string;
  parent: string | null;
  entries: FileEntry[];
  usb: UsbTransferStatus;
}

export interface UsbTransferResponse extends ApiResult {
  usb: UsbTransferStatus;
}

export interface StorageCategory {
  label: string;
  size: number;
  color: string;
}

export interface StorageVolume {
  total: number;
  used: number;
  available: number;
  categories: StorageCategory[];
}

export interface StorageReport extends ApiResult {
  userVolume: StorageVolume;
  dataPartition: StorageVolume;
  trashSize: number;
  usb: UsbTransferStatus;
}

export interface StorageArchive {
  addedAt?: string;
  name: string;
  size: number;
  modifiedAt: string;
}

export interface StorageArchivesResponse extends ApiResult {
  archives: StorageArchive[];
  usb: UsbTransferStatus;
}

export interface UpdateDetail {
  at: string;
  message: string;
  source: 'artemis' | 'rauc' | 'installer' | string;
  percent?: number;
}

export interface UpdateRecovery {
  detected: boolean;
  bootedSlot: string;
  failedSlot: string;
  message: string;
}

export interface UpdateRelease extends ReleaseNotes {
  detected: boolean;
  version: string;
}

export interface FirmwareUpdateStatus {
  available: boolean;
  active: boolean;
  state: 'idle' | 'pending-reboot' | 'required' | 'flashing' | 'succeeded' | 'failed' | 'unavailable' | string;
  required: boolean;
  pendingAfterReboot: boolean;
  image: string;
  message: string;
  details: UpdateDetail[];
  startedAt: string | null;
  finishedAt: string | null;
}

export interface UpdateStatus {
  id?: string;
  kind?: 'bundle' | 'soft' | string;
  active: boolean;
  state: 'idle' | 'starting' | 'installing' | 'succeeded' | 'failed' | 'rebooting' | string;
  bundle: string;
  progress: number | null;
  progressAvailable: boolean;
  message: string;
  details: UpdateDetail[];
  startedAt: string | null;
  finishedAt: string | null;
  rebootRequired: boolean;
  softUpdateCompleted?: boolean;
  firmware: FirmwareUpdateStatus;
  recovery?: UpdateRecovery | null;
  release?: UpdateRelease | null;
}

export interface UpdateResponse extends ApiResult {
  update: UpdateStatus;
}

export interface SystemTemperatureStatus extends ApiResult {
  temperatureC: number | null;
}

export interface WebsiteOpenResult extends ApiResult {
  url: string;
  offline?: boolean;
}

export interface CrashReport {
  earlierSession?: boolean;
  id: string;
  runtime: string;
  app: string;
  reason: string;
  message: string;
  detail?: string;
  occurredAt: number;
  diagnostics?: unknown;
}

export interface RecoveryStatus extends ApiResult {
  maintenance?: { id: string; message: string; failed: boolean } | null;
  report: CrashReport | null;
  watchdog?: {
    expected: string;
    label: string;
    recovering: boolean;
    heartbeatSeen: boolean;
    secondsSinceHeartbeat: number;
  };
}

export interface WifiStatus {
  ok: boolean;
  connected?: boolean;
  device?: string;
  message: string;
}

export interface WifiNetwork {
  ssid: string;
  security: string;
  connected: boolean;
  signal: number;
}

export interface WifiSnapshot {
  status: WifiStatus;
  networks: WifiNetwork[];
  error?: string | null;
}

export interface FootswitchRuntimeEvent {
  sequence?: number;
  switchId: number;
  switch?: number;
  name?: string;
  action: 'PRESS' | 'RELEASE' | string;
  pressed: boolean;
  edge?: string;
  line?: string;
  key?: string;
  timestamp?: number;
}

export interface FootswitchStatus {
  enabled: boolean;
  active: boolean;
  suspended: boolean;
  listenerActive?: boolean;
  mode: 'active' | 'ready' | 'handoff' | 'disabled' | string;
  message: string;
  owner?: string;
  port?: string;
  generation?: number;
}

export interface AudioLibraryEntry extends FileEntry {
  addedAt?: string;
  category: 'recordings' | 'imports';
  manageable: boolean;
}

export interface AudioLibraryResponse extends ApiResult {
  entries: AudioLibraryEntry[];
  usb: UsbTransferStatus;
}

export interface AssetLibraryEntry extends FileEntry {
  addedAt?: string;
  category: 'data' | 'imports';
  group: string;
}

export interface AssetLibraryResponse extends ApiResult {
  entries: AssetLibraryEntry[];
  usb: UsbTransferStatus;
}

export interface OnlineUpdateStatus {
  indicator: 'checking' | 'current' | 'ahead' | 'available' | 'unknown';
  state: 'ahead' | 'idle' | 'checking' | 'available' | 'up_to_date' | 'downloading' | 'ready' | 'failed' | 'cancelled';
  active: boolean;
  currentVersion: string;
  currentBuildId: string;
  cancelRequested?: boolean;
  release: { version: string; buildId: string; size: number; sha256: string; url: string; channel: string; releasedAt: string } | null;
  received: number;
  total: number;
  progress: number | null;
  path: string;
  message: string;
}

export type PackageAction = 'install' | 'update' | 'remove' | 'launch';
export interface PackageEntry {
  key: string;
  title: string;
  description: string;
  installed: boolean;
  actions: PackageAction[];
  notes: string[];
}
