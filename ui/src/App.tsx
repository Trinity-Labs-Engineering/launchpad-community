import { QRCodeSVG } from 'qrcode.react';
import { ConnectionTile, ConversionWizard } from './DeviceTools';
import { ChoiceStepper } from './ChoiceStepper';
import { PageBackContext } from './PageBack';
import { SlideDetails } from './SlideDetails';
import { SlideIcon } from './SlideIcon';
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { TerminalApp } from './TerminalApp';
import { DevicePasswordSetup } from './DevicePasswordSetup';
import { DevicePasswordRequired, terminalRequest } from './terminalApi';
import {
  AlertTriangle,
  AudioLines,
  SlidersHorizontal,
  Archive,
  ArrowRight,
  ArrowUp,
  Check,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Download,
  File,
  Eye,
  EyeOff,
  Folder,
  FolderOpen,
  FolderPlus,
  Globe2,
  Languages,
  HardDrive,
  KeyRound,
  LoaderCircle,
  Move,
  Music,
  Network,
  Pencil,
  Play,
  Power,
  RefreshCw,
  RotateCcw,
  Search,
  Settings,
  Trash2,
  Upload,
  Usb,
  Wifi,
  WifiHigh,
  WifiLow,
  WifiOff,
  WifiZero,
  X,
} from 'lucide-react';
import { fetchSshStatus, changeSshAccess, ApiRequestError, appAction, connectWifi, disconnectWifi, createFileDirectory, createStorageArchive, deleteFileEntries, dismissCrashReport, claimReleaseNotes, dismissReleaseNotes, emptyFileTrash, deleteHoustonData, factoryResetStorage, fetchCatalog, fetchFiles, fetchFootswitchStatus, fetchHoustonLoadingStatus, fetchRecoveryStatus, fetchStorageReport, fetchSystemPowerStatus, fetchSystemTemperature, fetchUpdateStatus, fetchWifi, flashFirmware, forgetWifi, installUpdateBundle, moveFileEntry, openWebsite, openWifiPortal, refreshWifiIpAddress, renameFileEntry, reportRuntimeHeartbeat, reportUiReady, requestSystemPower, requestUpdateReboot, restoreStorageArchive, retryUpdateBundle, setFootswitchUartEnabled, setUsbTransferEnabled, startSoftUpdate, subscribeFootswitchEvents } from './api';
import { initialiseLanguage } from '../../../i18n';
import { FirstBootSetup } from './FirstBootSetup';
import { fetchNamMode, setNamMode, type NamMode, fetchAudioBuffer, setAudioBuffer, type AudioBufferStatus, type SshStatus } from './api';
import type { AppSpec, CatalogPayload, CrashReport, FileCategory, FileEntry, FootswitchRuntimeEvent, FootswitchStatus, HoustonLoadingStatus, PackageAction, PackageEntry, StorageReport, StorageVolume, SystemPowerAction, SystemPowerStatus, UpdateStatus, WebsiteSpec, WifiNetwork, WifiSnapshot } from './types';
import { CategoryPage, categoryDestination, getCategory, LaunchpadNavigation, pageOffset, type AssetImportPageId, type PageId } from './LaunchpadNavigation';
import { ConfirmationDialog } from './ConfirmationDialog';
import { KineticCarousel, PositionDots } from './Carousel';
import { getPackagePrimaryAction, PackageRemovalDialog, PackagesPage, PackageTile, usePackageCatalog } from './PackagesPage';
import { isUsbTransferActive, UsbStatusProvider, useUsbStatus } from './UsbStatus';
import { ImportWizard, RecordingsPage } from './MediaPages';
import { formatFileSize } from './fileSize';
import { storageCategoryPresentation } from './StorageSummary';
import { AssetPage } from './AssetPages';
import { ArchiveManager } from './ArchiveManager';
import { FileLibraryNavigationContext, FileLibraryTitleContext, LibraryAction, type LibraryPage } from './FileLibrary';
import { IrIcon, NamIcon, RecordingIcon } from './HoustonImportIcons';
import { RecoveryActions } from './Recovery';
import { UpdatesPage, type UpdateTab } from './UpdatesPage';
import { UpdateDialog, UpdateProgressBar } from './UpdateDialog';
import { ReleaseNotesDialog, routeReleaseNotesFootswitch } from './ReleaseNotesDialog';
import { LanguageDialog } from './LanguageDialog';
import { LedCalibrationPage } from './LedCalibration';
import { titleTapSequence } from './conversionNavigation';
import { conversionEligible } from './DeviceTools';
import { startUiReadinessReporting } from './uiReadiness';
import { trackBackgroundAnimations } from './backgroundAnimations';
import toneLabLogo from './assets/TL_LOGO.png';
import tone3000Icon from './assets/tone3000-icon.svg';
import ultimateGuitarLogo from './assets/ultimate-guitar-logo.svg';

interface LaunchpadLocation {
  page: PageId;
  tab: UpdateTab;
  library?: boolean;
}

type StatusTone = 'idle' | 'ok' | 'error';
type PowerDialogState = 'options' | SystemPowerAction | null;
type HoustonCardStatusTone = 'ready' | 'loading' | 'error';

interface StatusState {
  message: string;
  tone: StatusTone;
  source?: 'houston';
}

interface HoustonCardStatus {
  message: string;
  tone: HoustonCardStatusTone;
}

const INITIAL_HOUSTON_LOADING_STATUS: HoustonLoadingStatus = {
  ok: true,
  available: false,
  title: 'Houston',
  message: 'Starting Houston',
  detail: 'Preparing the audio engine.',
  completed: 0,
  total: 7,
  progress: 0,
  dismissed: false,
};

function friendlyHoustonLoadingMessage(status: HoustonLoadingStatus): string {
  if (!status.available) return status.message;
  const source = `${status.message} ${status.detail}`.toLowerCase();
  if (source.includes('motherboard') || source.includes('firmware')) {
    return 'Checking Hardware';
  }
  if (source.includes('jack graph') || source.includes('route')) {
    return 'Connecting Your Rig';
  }
  if (source.includes('meter')) {
    return 'Starting Meters';
  }
  if (source.includes('guitarix')) {
    return 'Starting Effects';
  }
  if (source.includes('virtual stack') || source.includes('virtual audio stack')) {
    return 'Restoring Your Rig';
  }
  if (source.includes('jack') || source.includes('audio')) {
    return 'Starting Audio';
  }
  return 'Starting Houston';
}

function friendlyHoustonErrorMessage(message: string | undefined): string {
  const source = (message || '').toLowerCase();
  if (source.includes('usb') || source.includes('connected to the usb host')) {
    return 'Disable USB Transfer First';
  }
  if (source.includes('update')) {
    return 'Finish the Update First';
  }
  if (source.includes('missing executable') || source.includes('not installed')) {
    return 'Houston Is Not Installed';
  }
  if (source.includes('storage') || source.includes('not mounted')) {
    return 'Storage Is Unavailable';
  }
  if (source.includes('exited')) {
    return 'Houston Stopped Early';
  }
  if (source.includes('timeout') || source.includes('timed out')) {
    return 'Houston Took Too Long';
  }
  if (source.includes('audio') || source.includes('jack')) {
    return 'Audio Is Not Ready';
  }
  if (source.includes('busy') || source.includes('already')) {
    return 'Houston Is Busy';
  }
  return 'Unable to Launch Houston';
}

const CAROUSEL_PAGES: readonly PageId[] = ['apps', 'websites', 'packages', 'files', 'system'];

const FOOTSWITCH_KEYS = ['1', '2', '3', '4', '5'] as const;

// Keep Launchpad visually aligned with Houston without reading Houston's user-configurable palette.
const HOUSTON_DEFAULT_FILE_COLORS = [
  '#E63946', '#F15025', '#F15025', '#EAB308',
  '#65A30D', '#00C46E', '#0D9488', '#06B6D4',
  '#0EA5E9', '#2563EB', '#4F46E5', '#826AED',
  '#9333EA', '#D946EF', '#EC4899', '#E11D48',
] as const;

function animateNavigationIcon(event: ReactPointerEvent<HTMLDivElement>) {
  const target = event.target instanceof Element ? event.target.closest<HTMLElement>('.nav-button, .secondary-nav-button') : null;
  const icon = target?.querySelector<SVGSVGElement>('svg');
  if (target?.matches(':disabled') || !icon || typeof icon.animate !== 'function' || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
    return;
  }

  icon.getAnimations().forEach((animation) => animation.cancel());
  icon.animate(
    [
      { transform: 'scale(1) rotate(0deg)', filter: 'brightness(1)' },
      { transform: 'scale(0.82) rotate(-8deg)', filter: 'brightness(1.35)', offset: 0.3 },
      { transform: 'scale(1.12) rotate(5deg)', filter: 'brightness(1.6)', offset: 0.62 },
      { transform: 'scale(1) rotate(0deg)', filter: 'brightness(1)' },
    ],
    { duration: 360, easing: 'ease-in-out' },
  );
}

function normaliseKey(value: string) {
  return String(value || '').trim().toLowerCase();
}

function dispatchSyntheticFootswitchKey(key: string) {
  const eventInit: KeyboardEventInit = {
    key,
    bubbles: true,
    cancelable: true,
  };
  window.dispatchEvent(new KeyboardEvent('keydown', eventInit));
  window.dispatchEvent(new KeyboardEvent('keyup', eventInit));
}

function waitForUiPaint() {
  return new Promise<void>((resolve) => {
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => resolve());
    });
  });
}

function isTextInputTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  if (target.isContentEditable) {
    return true;
  }
  return target.matches('input:not([type="checkbox"]):not([type="radio"]), textarea, select');
}

function isVerticallyScrollable(element: HTMLElement) {
  const style = window.getComputedStyle(element);
  const overflowY = style.overflowY || style.overflow;
  return ['auto', 'scroll'].includes(overflowY) && element.scrollHeight - element.clientHeight > 4;
}

function scrollableAncestors(start: Element | null) {
  const elements: HTMLElement[] = [];
  let current = start;
  while (current && current !== document.body && current !== document.documentElement) {
    if (current instanceof HTMLElement && isVerticallyScrollable(current)) {
      elements.push(current);
    }
    current = current.parentElement;
  }
  return elements;
}

function visibleArea(element: HTMLElement) {
  const rect = element.getBoundingClientRect();
  const width = Math.max(0, Math.min(rect.right, window.innerWidth) - Math.max(rect.left, 0));
  const height = Math.max(0, Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0));
  return width * height;
}

function currentScrollableTarget() {
  const activeElement = document.activeElement;
  if (activeElement instanceof HTMLElement) {
    const activeScrollable = scrollableAncestors(activeElement).find((element) => element.closest('.content-frame'));
    if (activeScrollable) {
      return activeScrollable;
    }
  }

  const candidates = Array.from(
    document.querySelectorAll<HTMLElement>(
      '.content-frame [data-footswitch-scroll="true"], .content-frame .list-panel, .content-frame main, .content-frame',
    ),
  );
  return candidates
    .filter(isVerticallyScrollable)
    .sort((left, right) => visibleArea(right) - visibleArea(left))[0] ?? null;
}

function scrollActiveContent(direction: -1 | 1) {
  const target = currentScrollableTarget();
  if (!target) {
    return false;
  }
  const maxScroll = Math.max(0, target.scrollHeight - target.clientHeight);
  if ((direction < 0 && target.scrollTop <= 1) || (direction > 0 && target.scrollTop >= maxScroll - 1)) {
    return false;
  }
  target.scrollBy({
    top: direction * Math.max(160, target.clientHeight * 0.72),
    behavior: 'smooth',
  });
  return true;
}

function IconBadge({ letter, primary, accent, small = false }: { letter: string; primary: string; accent: string; small?: boolean }) {
  return (
    <div
      className={small ? 'icon-badge icon-badge--small' : 'icon-badge'}
      style={{
        background: primary,
        borderColor: accent,
        color: accent,
        boxShadow: `0 0 28px ${accent}25`,
      }}
      aria-hidden="true"
    >
      {letter}
    </div>
  );
}

function ActionButton({
  children,
  icon,
  ariaLabel,
  ariaDescribedBy,
  onClick,
  tone = 'neutral',
  disabled = false,
}: {
  children?: ReactNode;
  icon?: ReactNode;
  ariaLabel?: string;
  ariaDescribedBy?: string;
  onClick?: () => void;
  tone?: 'neutral' | 'primary' | 'danger' | 'update';
  disabled?: boolean;
}) {
  return (
    <button type="button" className={`action-button action-button--${tone}`} aria-label={ariaLabel} aria-describedby={ariaDescribedBy} onClick={onClick} disabled={disabled}>
      {icon}
      {children != null ? <span>{children}</span> : null}
    </button>
  );
}

function SecondaryNav({ children, label }: { children: ReactNode; label: string }) {
  return (
    <nav className="secondary-nav" aria-label={label}>
      {children}
    </nav>
  );
}

function CarouselNavigation({ previous, next, busy, onMove }: {
  previous: boolean;
  next: boolean;
  busy: boolean;
  onMove: (direction: -1 | 1) => void;
}) {
  return (
    <nav className="carousel-navigation" aria-label="Carousel traversal">
      {previous && <button type="button" className="carousel-nav carousel-nav--previous"
        aria-label="Previous Item" title="Previous Item" disabled={busy} onClick={() => onMove(-1)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12 13 3v6h8v6h-8v6z" /></svg>
      </button>}
      {next && <button type="button" className="carousel-nav carousel-nav--next"
        aria-label="Next Item" title="Next Item" disabled={busy} onClick={() => onMove(1)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m21 12-10 9v-6H3V9h8V3z" /></svg>
      </button>}
    </nav>
  );
}

function Tone3000Icon() {
  return <img className="icon-badge tone3000-brand-icon" src={tone3000Icon} alt="" aria-hidden="true" draggable={false} />;
}

function AppTile({
  app,
  busy,
  houstonStatus,
  onAction,
}: {
  app: AppSpec;
  busy: boolean;
  houstonStatus?: HoustonCardStatus;
  onAction: (appId: string, action: 'launch' | 'install' | 'update' | 'uninstall') => void;
}) {
  if (app.appId === 'shuttle') return <ConnectionTile tool="shuttle" title={app.title} description={app.description} notes={app.installNote ? [app.installNote] : []} busy={busy}/>;
  const runOnly = app.standard;
  const singleAction = runOnly || !app.installed;
  const centeredAction = runOnly && app.installed && app.appId !== 'houston';
  const launchStatus = app.appId === 'houston' ? houstonStatus : undefined;
  return (
    <article className={`${singleAction ? 'launch-tile launch-tile--single-action' : 'launch-tile'}${app.appId === 'houston' ? ' launch-tile--houston' : ''}${centeredAction ? ' launch-tile--centered-action' : ''}`}>
      {app.appId === 'houston' ? <>
        <div className="houston-header-area">
          <div className="houston-heading">
            <img className="icon-badge slide-brand-badge houston-brand-icon" src={toneLabLogo} alt="" aria-hidden="true" draggable={false} />
            <div className="tile-copy">
              <h2>{app.title}</h2>
              {app.version && <span className="slide-version-pill" aria-label={`Houston version ${app.version}`}>{app.version}</span>}
            </div>
          </div>
        </div>
      </> : <>
        <div className="slide-heading">
          {['guitarix', 'shuttle'].includes(app.appId) ? <SlideIcon id={app.appId} /> : <IconBadge letter={app.iconLetter} primary={app.iconPrimary} accent={app.iconAccent} />}
          <div className={`slide-heading-copy${['musescore4', 'mixing-station'].includes(app.appId) ? ' slide-heading-copy--compact' : ''}`}><h2>{app.title}</h2></div>
        </div>
        <SlideDetails id={app.appId} description={app.description} setup={app.installNote ? [app.installNote] : []} />
      </>}
      {!app.installed ? (
        <div className="tile-actions tile-actions--single" data-no-swipe="true">
          <ActionButton icon={<Download size={23} />} tone="primary" onClick={() => onAction(app.appId, 'install')} disabled={busy}>
            Install
          </ActionButton>
        </div>
      ) : !runOnly && (
        <div className="tile-actions" data-no-swipe="true">
          <ActionButton icon={<RefreshCw size={21} />} tone="update" onClick={() => onAction(app.appId, 'update')} disabled={busy}>
            Update
          </ActionButton>
          {app.uninstallSupported !== false && <ActionButton icon={<Trash2 size={21} />} tone="danger" onClick={() => onAction(app.appId, 'uninstall')} disabled={busy}>
            Delete
          </ActionButton>}
        </div>
      )}
      {app.installed || launchStatus ? (
        <div className="tile-run-action tile-run-action--launch" data-no-swipe="true" data-status={launchStatus?.tone}>
          <ActionButton
            icon={launchStatus?.tone === 'loading'
              ? <LoaderCircle size={23} className="houston-launch-spinner" aria-hidden="true" />
              : <Play size={34.5} aria-hidden="true" />}
            ariaLabel={`Run ${app.title}`}
            ariaDescribedBy={launchStatus ? 'houston-launch-status' : undefined}
            onClick={() => onAction(app.appId, 'launch')}
            disabled={busy || !app.installed}
          >
            {!launchStatus && 'Launch'}
            {launchStatus && <span id="houston-launch-status" className="houston-launch-status" role="status" aria-live="polite">
              {launchStatus.message}
            </span>}
          </ActionButton>
        </div>
      ) : null}
    </article>
  );
}

function WebsiteTile({
  website,
  busy,
  onOpen,
}: {
  website: WebsiteSpec;
  busy: boolean;
  onOpen: (websiteId: string) => void;
}) {
  return (
    <article className="launch-tile launch-tile--centered-action">
      <div className="slide-heading">
      {website.websiteId === 'google'
        ? <SlideIcon id={website.websiteId} />
        : website.websiteId === 'tone-3000'
        ? <Tone3000Icon />
        : website.websiteId === 'ultimate-guitar' || website.websiteId === 'trinity-labs'
          ? <img className="icon-badge tone3000-brand-icon" src={website.websiteId === 'ultimate-guitar' ? ultimateGuitarLogo : toneLabLogo} alt="" aria-hidden="true" draggable={false} />
          : <IconBadge letter={website.iconLetter} primary={website.iconPrimary} accent={website.iconAccent} />}
      <div className="slide-heading-copy"><h2>{website.title}</h2></div>
      </div>
      <SlideDetails id={website.websiteId} description={website.description} />
      <div className="tile-run-action" data-no-swipe="true">
        <ActionButton icon={<Globe2 size={22} aria-hidden="true" />} onClick={() => onOpen(website.websiteId)} disabled={busy}>
          Open
        </ActionButton>
      </div>
    </article>
  );
}

function AppsPage({
  apps,
  activeIndex,
  onMove,
  busy,
  houstonUnavailable,
  houstonStatus,
  onAction,
  packageBusy,
  onPackageAction,
  onPackageRemove,
}: {
  apps: (AppSpec | PackageEntry)[];
  activeIndex: number;
  onMove: (direction: -1 | 1) => void;
  busy: boolean;
  houstonUnavailable: boolean;
  houstonStatus: HoustonCardStatus;
  onAction: (appId: string, action: 'launch' | 'install' | 'update' | 'uninstall') => void;
  packageBusy: boolean;
  onPackageAction: (entry: PackageEntry, action: PackageAction) => void;
  onPackageRemove: (entry: PackageEntry) => void;
}) {
  if (apps.length === 0) {
    return (
      <main className="page page--centered">
        <h1>Launchpad</h1>
        <div className="empty-state">
          <p>No supported applications are available.</p>
        </div>
      </main>
    );
  }

  const safeIndex = Math.max(0, Math.min(apps.length - 1, activeIndex));
  return (
    <main className="page page--tiles">
      <KineticCarousel
        items={apps}
        activeIndex={safeIndex}
        onMove={onMove}
        getKey={app => 'key' in app ? `package:${app.key}` : app.appId}
        renderItem={app => 'key' in app
          ? <PackageTile entry={app} busy={packageBusy} onAction={onPackageAction} onRemove={onPackageRemove} />
          : <AppTile app={app} busy={busy || (app.appId === 'houston' && houstonUnavailable)} houstonStatus={houstonStatus} onAction={onAction} />}
      />
      <PositionDots count={apps.length} activeIndex={safeIndex} />

    </main>
  );
}

function WebsitesPage({
  websites,
  activeIndex,
  onMove,
  busy,
  onOpen,
}: {
  websites: WebsiteSpec[];
  activeIndex: number;
  onMove: (direction: -1 | 1) => void;
  busy: boolean;
  onOpen: (websiteId: string) => void;
}) {
  const safeIndex = Math.max(0, Math.min(websites.length - 1, activeIndex));
  return (
    <main className="page page--tiles websites-page">
      <KineticCarousel
        label="Websites"
        items={websites}
        activeIndex={safeIndex}
        onMove={onMove}
        getKey={(website) => website.websiteId}
        renderItem={(website) => <WebsiteTile website={website} busy={busy} onOpen={onOpen} />}
      />
      <PositionDots count={websites.length} activeIndex={safeIndex} />
    </main>
  );
}

function Tone3000Page({ websiteDisabled, onOpenWebsite }: {
  websiteDisabled: boolean;
  onOpenWebsite: () => void;
}) {
  return (
    <main className="media-page asset-choices" aria-label="TONE3000 options">
      <button type="button" className="asset-choice" aria-label="Open TONE3000 website" disabled={websiteDisabled} onClick={onOpenWebsite}>
        <span className="asset-choice-icon asset-choice-icon--library"><Globe2 aria-hidden="true" /></span>
        <h1>TONE3000 Website</h1>
        <p>Browse and download new captures from TONE3000.</p>
        <ArrowRight className="asset-choice-arrow" aria-hidden="true" />
      </button>
    </main>
  );
}

type FileDialogKind = 'mkdir' | 'rename' | 'move' | 'delete' | 'empty-trash' | 'install' | 'soft-update' | 'firmware' | 'archive' | 'restore' | 'factory-reset' | 'delete-houston-data';
type FileTabId = FileCategory | 'storage';

const FILE_CATEGORIES: Array<{ id: FileTabId; label: string; description: string }> = [
  { id: 'data', label: 'Artemis Data', description: 'Browse and manage the complete Artemis data partition, including Downloads, NAM, and IR.' },
];
const STORAGE_CATEGORY = { id: 'storage' as const, label: 'Storage', description: 'Read-only space usage for the transfer drive and protected Artemis data.' };
const UPDATE_CATEGORY = { id: 'updates' as const, label: 'Updates', description: 'Install signed software bundles, apply beta Git updates, and keep STM32 firmware aligned with the current Artemis system.' };
const RECORDINGS_VIRTUAL_PATH = '__artemis_recordings__';
const IMPORTS_VIRTUAL_PATH = '__artemis_imports__';
const HIDDEN_DATA_FOLDERS = new Set([
  'config',
  'downloads',
  'imports',
  'ir',
  'launchpad',
  'logs',
  'midi',
  'nam',
  'objects',
  'pedalboards',
  'presets',
  'real-pedals',
  'recordings',
  'run',
  'setlists',
  'songs',
  'state',
]);

function normaliseFolderName(name: string) {
  return name.toLocaleLowerCase().replace(/[\s_]+/g, '-');
}

function isHiddenDataFolder(name: string) {
  const normalised = normaliseFolderName(name);
  return HIDDEN_DATA_FOLDERS.has(normalised) || (normalised.includes('chromium') && normalised.includes('profile'));
}

function splitFileSize(bytes: number) {
  const formatted = formatFileSize(bytes);
  const separator = formatted.lastIndexOf(' ');
  if (separator < 0) {
    return { value: formatted, unit: '' };
  }
  return {
    value: formatted.slice(0, separator),
    unit: formatted.slice(separator + 1),
  };
}

function formatFileDate(value: string) {
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) {
    return '';
  }
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(timestamp);
}

function isUpdateBundle(category: FileTabId, entry: FileEntry | null) {
  return Boolean(category === 'updates' && entry?.kind === 'file' && entry.updateBundle === true);
}

type StorageViewId = 'user' | 'data';

function storageCategoryIcon(label: string) {
  const category = label.toLowerCase();
  if (category.includes('recording')) return <Music size={19} aria-hidden="true" />;
  if (category.includes('download')) return <Download size={19} aria-hidden="true" />;
  if (category.includes('update')) return <RefreshCw size={19} aria-hidden="true" />;
  if (category.includes('import')) return <Upload size={19} aria-hidden="true" />;
  if (category.includes('trash')) return <Trash2 size={19} aria-hidden="true" />;
  if (category.includes('transfer') || category.includes('usb')) return <Usb size={19} aria-hidden="true" />;
  if (category.includes('app') || category.includes('setting')) return <Settings size={19} aria-hidden="true" />;
  if (category.includes('log')) return <File size={19} aria-hidden="true" />;
  return <HardDrive size={19} aria-hidden="true" />;
}

function StorageOverview({ volume, title }: { volume: StorageVolume; title: string }) {
  const total = Math.max(1, volume.total);
  const freePercent = Math.max(0, Math.min(100, (volume.available / total) * 100));
  const freeSize = splitFileSize(volume.available);
  const categories = volume.categories.map(item => ({
    ...storageCategoryPresentation(item),
    sourceLabel: item.label,
    size: item.size,
    width: `${Math.min(100, (item.size / total) * 100)}%`,
  }));
  const breakdown = [...categories].sort((left, right) => right.size - left.size);

  return (
    <section className="storage-overview" aria-label={`${title} Storage`} data-footswitch-scroll="true">
      <div className="storage-hero">
        <h2>Free Space</h2>
        <div className="storage-free-value">
          <strong>{freeSize.value}</strong>
          <span>{freeSize.unit}</span>
        </div>
        <div
          className="storage-capacity-bar"
          role="img"
          aria-label={`${formatFileSize(volume.used)} Used, ${formatFileSize(volume.available)} Free`}
        >
          {categories.filter(item => item.size > 0).map(item => (
            <span key={item.sourceLabel} title={`${item.label}: ${formatFileSize(item.size)}`}
              style={{ background: item.color, width: item.width }} />
          ))}
          <span className="storage-capacity-free" style={{ width: `${freePercent}%` }} />
        </div>
        <div className="storage-capacity-summary">
          <span>{formatFileSize(volume.used)} Used</span>
          <span>{formatFileSize(volume.total)} Total</span>
        </div>
      </div>

      <div className="storage-usage">
        <h2>Storage Breakdown</h2>
        <dl className="storage-usage-list">
          {breakdown.map(item => (
            <div key={item.sourceLabel} className="storage-usage-row">
              <dt>
                <span className="storage-category-icon" style={{ color: item.color, background: `color-mix(in srgb, ${item.color} 15%, transparent)` }}>
                  {storageCategoryIcon(item.sourceLabel)}
                </span>
                <span className="storage-category-copy">
                  {item.label}
                  <span className="storage-category-track" aria-hidden="true">
                    <i style={{ background: item.color, width: item.width }} />
                  </span>
                </span>
              </dt>
              <dd>{formatFileSize(item.size)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

function fileEntryIcon(entry: FileEntry) {
  if (entry.kind === 'recording') {
    return <Music size={30} />;
  }
  if (entry.kind === 'directory') {
    return <Folder size={30} />;
  }
  return <File size={30} />;
}

function fileEntryColor(entry: FileEntry) {
  const key = `${entry.kind}:${entry.path || entry.name}`;
  let hash = 0;
  for (const character of key) hash = ((hash * 31) + character.charCodeAt(0)) >>> 0;
  const foreground = HOUSTON_DEFAULT_FILE_COLORS[hash % HOUSTON_DEFAULT_FILE_COLORS.length];
  return {
    foreground,
    background: `${foreground}29`,
  };
}

function FilesPage({
  updatesOnly,
  storageOnly = false,
  showingArchiveLibrary = false,
  onOpenArchiveLibrary,
  busy,
  updateActive,
  update,
  setStatus,
  onBusyChange,
  onStartUpdate,
  onStartSoftUpdate,
  onStartFirmware,
}: {
  updatesOnly: boolean;
  storageOnly?: boolean;
  showingArchiveLibrary?: boolean;
  onOpenArchiveLibrary?: () => void;
  busy: boolean;
  updateActive: boolean;
  update: UpdateStatus | null;
  setStatus: (message: string, tone?: StatusTone) => void;
  onBusyChange: (label: string) => void;
  onStartUpdate: (path: string) => Promise<{ ok: boolean; message?: string }>;
  onStartSoftUpdate: () => Promise<{ ok: boolean; message?: string }>;
  onStartFirmware: () => Promise<{ ok: boolean; message?: string }>;
}) {
  const categories = updatesOnly ? [UPDATE_CATEGORY] : storageOnly ? [STORAGE_CATEGORY] : FILE_CATEGORIES;
  const [category, setCategory] = useState<FileTabId>(updatesOnly ? 'updates' : storageOnly ? 'storage' : 'data');
  const [currentPath, setCurrentPath] = useState('');
  const [parentPath, setParentPath] = useState<string | null>(null);
  const [pathHistory, setPathHistory] = useState<string[]>(['']);
  const [pathHistoryIndex, setPathHistoryIndex] = useState(0);
  const [searchQuery, setSearchQuery] = useState('');
  const [showHiddenFolders, setShowHiddenFolders] = useState(false);
  const [entries, setEntries] = useState<FileEntry[]>([]);
  const [selectedEntries, setSelectedEntries] = useState<FileEntry[]>([]);
  const [storageReport, setStorageReport] = useState<StorageReport | null>(null);
  const [storageView, setStorageView] = useState<StorageViewId>('data');
  const showingArtemisData = storageView === 'data';
  const [storageFailed, setStorageFailed] = useState(false);
  const [archiveMode, setArchiveMode] = useState<'restore' | 'merge'>('restore');
  const [archiveCheck, setArchiveCheck] = useState<{ requiresFlatten: boolean; legacyCount: number; skippedPresets?: { name: string; reason: string }[] } | null>(null);
  const [archiveChecking, setArchiveChecking] = useState(false);
  const [archiveError, setArchiveError] = useState('');
  const [resetOptions, setResetOptions] = useState(false);
  const { usb } = useUsbStatus();
  const [loading, setLoading] = useState(false);
  const [dialog, setDialog] = useState<FileDialogKind | null>(null);
  const [dialogValue, setDialogValue] = useState('');

  // Artemis Data lives on the internal data partition and remains available
  // while the separate user-files volume is connected to a USB host.
  const storageLocked = category !== 'data' && category !== 'storage' && (usb?.localMounted === false || usb?.mode === 'usb');
  const usbTransferActive = isUsbTransferActive(usb);
  const fileActionsLocked = busy || updateActive || loading || storageLocked;
  const categoryInfo = categories.find((item) => item.id === category) ?? categories[0];
  const firmware = update?.firmware;
  const selected = selectedEntries.length === 1 ? selectedEntries[0] : null;
  const selectedIsVirtualFolder = selectedEntries.some((entry) => entry.path === RECORDINGS_VIRTUAL_PATH || entry.path === IMPORTS_VIRTUAL_PATH);
  const selectedPresetUsages = useMemo(() => {
    const usages = new Map<string, { name: string; path: string }>();
    selectedEntries.forEach((entry) => {
      (entry.presetUsages ?? []).forEach((usage) => usages.set(`${usage.path}:${usage.name}`, usage));
    });
    return [...usages.values()].sort((left, right) => left.name.localeCompare(right.name));
  }, [selectedEntries]);
  const atVirtualDataRoot = (category === 'recordings' || category === 'imports') && parentPath === null;

  const loadFiles = useCallback(async () => {
    setLoading(true);
    try {
      if (category === 'storage') {
        setStorageFailed(false);
        const response = await fetchStorageReport();
        setStorageReport(response);
        setEntries([]);
        setCurrentPath('');
        setParentPath(null);
        setSelectedEntries([]);
        return;
      }
      const response = await fetchFiles(category, currentPath);
      const dataRootEntries = category === 'data' && response.path === ''
        ? response.entries.filter((entry) => !['imports', 'recordings'].includes(normaliseFolderName(entry.name)))
        : response.entries;
      const nextEntries = category === 'data' && response.path === ''
        ? [
          {
            name: 'Recordings',
            path: RECORDINGS_VIRTUAL_PATH,
            kind: 'directory' as const,
            size: 0,
            modifiedAt: '',
            updateBundle: false,
          },
          {
            name: 'Imports',
            path: IMPORTS_VIRTUAL_PATH,
            kind: 'directory' as const,
            size: 0,
            modifiedAt: '',
            updateBundle: false,
          },
          ...dataRootEntries,
        ]
        : dataRootEntries;
      setEntries(nextEntries);
      setCurrentPath(response.path);
      setParentPath(response.parent);
      setSelectedEntries([]);
      setStorageReport(null);
    } catch (error) {
      setEntries([]);
      setSelectedEntries([]);
      if (category === 'storage') setStorageFailed(true);
      setStatus(error instanceof Error ? error.message : 'Unable to load files.', 'error');
    } finally {
      setLoading(false);
    }
  }, [category, currentPath, setStatus]);


  useEffect(() => {
    void loadFiles();
  }, [loadFiles, usbTransferActive]);

  const changeCategory = (nextCategory: FileTabId) => {
    if (busy || loading || nextCategory === category) {
      return;
    }
    setCategory(nextCategory);
    setCurrentPath('');
    setParentPath(null);
    setPathHistory(['']);
    setPathHistoryIndex(0);
    setSearchQuery('');
    setSelectedEntries([]);
    setStatus('');
  };

  const navigateTo = (path: string) => {
    if (fileActionsLocked || category === 'recordings' || category === 'storage') {
      return;
    }
    if (category === 'data' && (path === RECORDINGS_VIRTUAL_PATH || path === IMPORTS_VIRTUAL_PATH)) {
      setCategory(path === RECORDINGS_VIRTUAL_PATH ? 'recordings' : 'imports');
      setCurrentPath('');
      setParentPath(null);
      setPathHistory(['']);
      setPathHistoryIndex(0);
      setSelectedEntries([]);
      setSearchQuery('');
      return;
    }
    if (path !== currentPath) {
      const nextHistory = [...pathHistory.slice(0, pathHistoryIndex + 1), path];
      setPathHistory(nextHistory);
      setPathHistoryIndex(nextHistory.length - 1);
    }
    setCurrentPath(path);
    setSelectedEntries([]);
    setSearchQuery('');
  };

  const leaveVirtualDataFolder = () => {
    if (fileActionsLocked || (category !== 'recordings' && category !== 'imports')) return;
    setCategory('data');
    setCurrentPath('');
    setParentPath(null);
    setPathHistory(['']);
    setPathHistoryIndex(0);
    setSelectedEntries([]);
    setSearchQuery('');
  };

  const navigateHistory = (offset: -1 | 1) => {
    if (fileActionsLocked) return;
    const nextIndex = pathHistoryIndex + offset;
    const nextPath = pathHistory[nextIndex];
    if (nextPath === undefined) return;
    setPathHistoryIndex(nextIndex);
    setCurrentPath(nextPath);
    setSelectedEntries([]);
    setSearchQuery('');
  };

  const openDialog = (kind: FileDialogKind, archiveName = '') => {
    if (busy || loading) {
      return;
    }
    if (kind !== 'firmware' && storageLocked) {
      setStatus('Disable USB data transfer before changing files on Artemis.', 'error');
      return;
    }
    if (kind === 'rename') {
      setDialogValue(selected?.name ?? '');
    } else if (kind === 'move') {
      setDialogValue(currentPath);
    } else if (kind === 'restore') {
      setArchiveCheck(null); setArchiveError('');
      setDialogValue(archiveName);
    } else {
      setDialogValue('');
    }
    setDialog(kind);
  };

  const performAction = async (
    busyLabel: string,
    pendingMessage: string,
    fallbackSuccess: string,
    action: () => Promise<{ ok: boolean; message?: string }>,
    options: { refreshFiles?: boolean } = {},
  ) => {
    onBusyChange(busyLabel);
    setStatus(pendingMessage);
    try {
      const result = await action();
      setStatus(result.message || fallbackSuccess, result.ok ? 'ok' : 'error');
      setSelectedEntries([]);
      if (options.refreshFiles !== false) {
        await loadFiles();
      }
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'File action failed.', 'error');
    } finally {
      onBusyChange('');
    }
  };

  const confirmDialog = async () => {
    const activeDialog = dialog;
    if (!activeDialog) {
      return;
    }

    const value = dialogValue.trim();
    if ((activeDialog === 'mkdir' || activeDialog === 'rename' || activeDialog === 'archive') && !value) {
      setStatus('Enter a name first.', 'error');
      return;
    }
    if (activeDialog === 'restore' && !value) {
      setStatus('Choose an archive to restore.', 'error');
      return;
    }
    const needsSingleSelection = activeDialog === 'rename' || activeDialog === 'move' || activeDialog === 'install';
    if ((needsSingleSelection && !selected) || (activeDialog === 'delete' && selectedEntries.length === 0)) {
      setDialog(null);
      setStatus('Select an item first.', 'error');
      return;
    }
    if (category === 'storage' && !['empty-trash', 'archive', 'restore', 'factory-reset', 'delete-houston-data'].includes(activeDialog)) {
      setDialog(null);
      setStatus('Storage is a read-only summary.', 'error');
      return;
    }

    if (activeDialog === 'restore' && !archiveCheck) {
      setArchiveChecking(true); setArchiveError(''); onBusyChange('Checking archive compatibility…');
      try {
        const result = await restoreStorageArchive(value, 'inspect');
        if (!result.ok) throw new Error(result.message || 'Unable to inspect archive.');
        setArchiveCheck(result.archive);
      } catch (error) {
        setArchiveError(error instanceof Error ? error.message : 'Unable to inspect archive.');
      } finally { setArchiveChecking(false); onBusyChange(''); }
      return;
    }
    setDialog(null);
    if (activeDialog === 'empty-trash') {
      await performAction(
        'files:empty-trash',
        'Emptying trash...',
        'Trash emptied.',
        emptyFileTrash,
      );
      return;
    }
    if (activeDialog === 'archive') {
      await performAction(
        'storage:archive',
        'Creating archive on the USB transfer drive...',
        'Archive saved to the USB transfer drive.',
        () => createStorageArchive(value),
      );
      return;
    }
    if (activeDialog === 'restore') {
      await performAction(
        'storage:restore',
        'Restoring Artemis data...',
        'Artemis data restored.',
        () => restoreStorageArchive(value, archiveMode, archiveCheck?.requiresFlatten ?? false),
      );
      return;
    }
    if (activeDialog === 'delete-houston-data') {
      await performAction('storage:delete-houston-data', 'Deleting Houston data...', 'Houston data deleted.', deleteHoustonData);
      return;
    }
    if (activeDialog === 'factory-reset') {
      await performAction(
        'storage:factory-reset',
        'Resetting device...',
        'Factory reset started. Launchpad is restarting to clear browser data.',
        factoryResetStorage,
      );
      return;
    }
    if (category === 'storage') {
      setStatus('Storage is a summary view.', 'error');
      return;
    }
    if (activeDialog === 'mkdir') {
      await performAction(
        'files:mkdir',
        `Creating ${value}...`,
        'Folder created.',
        () => createFileDirectory(category, currentPath, value),
      );
      return;
    }
    if (activeDialog === 'rename' && selected) {
      await performAction(
        'files:rename',
        `Renaming ${selected.name}...`,
        'Item renamed.',
        () => renameFileEntry(category, selected.path, value),
      );
      return;
    }
    if (activeDialog === 'move' && selected) {
      await performAction(
        'files:move',
        `Moving ${selected.name}...`,
        'Item moved.',
        () => moveFileEntry(category, selected.path, value),
      );
      return;
    }
    if (activeDialog === 'delete' && selectedEntries.length > 0) {
      const count = selectedEntries.length;
      await performAction(
        'files:delete',
        count === 1 ? `Deleting ${selectedEntries[0].name}...` : `Deleting ${count} files...`,
        count === 1 ? 'Item deleted.' : `${count} files deleted.`,
        () => deleteFileEntries(
          category,
          selectedEntries.map((entry) => entry.path),
          selectedPresetUsages.length > 0,
        ),
      );
      return;
    }
    if (activeDialog === 'install' && selected) {
      await performAction(
        'files:install-update',
        `Preparing installation of ${selected.name}...`,
        'Update installation started.',
        () => onStartUpdate(selected.path),
        { refreshFiles: false },
      );
      return;
    }
    if (activeDialog === 'soft-update') {
      await performAction(
        'updates:soft',
        'Preparing a soft update from Git...',
        'Soft update started. Artemis will restart automatically.',
        onStartSoftUpdate,
        { refreshFiles: false },
      );
      return;
    }
    if (activeDialog === 'firmware') {
      await performAction(
        'updates:firmware',
        `Preparing to flash ${firmware?.image || 'the current STM32 firmware image'}...`,
        'STM32 firmware flashing started.',
        onStartFirmware,
        { refreshFiles: false },
      );
      return;
    }
  };

  const toggleSelectedEntry = (entry: FileEntry) => {
    setSelectedEntries((current) => {
      const active = current.some((selectedEntry) => selectedEntry.path === entry.path);
      if (entry.kind !== 'file') {
        return active && current.length === 1 ? [] : [entry];
      }
      const looseFiles = current.every((selectedEntry) => selectedEntry.kind === 'file') ? current : [];
      return active
        ? looseFiles.filter((selectedEntry) => selectedEntry.path !== entry.path)
        : [...looseFiles, entry];
    });
  };

  const visibleEntries = useMemo(() => {
    const query = searchQuery.trim().toLocaleLowerCase();
    return entries.filter((entry) => {
      const hiddenAtDataRoot = category === 'data'
        && currentPath === ''
        && entry.path !== RECORDINGS_VIRTUAL_PATH
        && entry.path !== IMPORTS_VIRTUAL_PATH
        && isHiddenDataFolder(entry.name);
      const notDefaultDataFolder = category === 'data'
        && currentPath === ''
        && entry.path !== RECORDINGS_VIRTUAL_PATH
        && entry.path !== IMPORTS_VIRTUAL_PATH;
      if ((hiddenAtDataRoot || notDefaultDataFolder) && !showHiddenFolders) return false;
      return !query || entry.name.toLocaleLowerCase().includes(query);
    });
  }, [category, currentPath, entries, searchQuery, showHiddenFolders]);
  const dialogTitle = dialog === 'mkdir'
    ? 'Create Folder'
    : dialog === 'rename'
      ? `Rename ${selected?.name ?? 'item'}`
      : dialog === 'move'
        ? `Move ${selected?.name ?? 'item'}`
        : dialog === 'delete'
          ? selectedEntries.length > 1
            ? `Delete ${selectedEntries.length} Files?`
            : `Delete ${selected?.name ?? 'item'}?`
          : dialog === 'empty-trash'
            ? 'Empty Trash?'
            : dialog === 'install'
              ? `Install ${selected?.name ?? 'update'}?`
              : dialog === 'soft-update'
                ? 'Install Soft Update?'
                : dialog === 'firmware'
                  ? firmware?.required ? 'Complete Required Firmware Update?' : 'Reflash STM32 Firmware?'
                  : dialog === 'archive'
                    ? 'Create Archive'
                    : dialog === 'restore'
                      ? (archiveMode === 'merge' ? 'Merge Archive' : 'Replace Artemis Data?')
                      : dialog === 'delete-houston-data' ? 'Delete Houston Data?' : 'Factory Reset?';
  const isUpdateDialog = dialog === 'install' || dialog === 'soft-update' || dialog === 'firmware';
  const dialogAction = dialog === 'restore'
    ? archiveChecking ? 'Checking…' : !archiveCheck ? 'Check' : archiveCheck.requiresFlatten ? 'Flatten' : archiveMode === 'merge' ? 'Merge' : 'Restore'
    : dialog === 'archive' || dialog === 'mkdir' ? 'Create'
      : dialog === 'empty-trash' ? 'Empty'
        : dialog === 'factory-reset' ? 'Reset'
          : dialog === 'delete' || dialog === 'delete-houston-data' ? 'Delete'
            : dialog === 'move' ? 'Move' : 'Save';
  const FilesContainer = showingArchiveLibrary ? 'div' : 'main';

  return (
    <FilesContainer className={category === 'storage' ? `page page--files page--files-storage${showingArchiveLibrary ? ' page--archive-library' : ''}` : 'page page--files'}>
      {showingArchiveLibrary ? <ArchiveManager dialogActive={dialog !== null} busy={busy} updateActive={updateActive} onBusyChange={onBusyChange} onArchive={() => openDialog('archive')} onRestore={(archive) => { setArchiveMode('restore'); openDialog('restore', archive.name); }} /> : <>
        <SecondaryNav label={`${updatesOnly ? 'Updates' : category === 'storage' ? 'Storage' : 'Files'} Actions`}>
          {category === 'storage' ? (
            <button type="button" className={`secondary-nav-button${showingArtemisData ? ' secondary-nav-button--active' : ''}`}
              onClick={() => setStorageView(current => current === 'data' ? 'user' : 'data')}
              aria-label="Artemis Data or Your Files" aria-pressed={showingArtemisData}>
              {showingArtemisData ? <HardDrive aria-hidden="true" /> : <FolderOpen aria-hidden="true" />}
              <span>{showingArtemisData ? 'Data' : 'Files'}</span>
            </button>
          ) : null}
          {storageOnly ? (
            <button
              type="button"
              className="secondary-nav-button"
              onClick={onOpenArchiveLibrary}
              disabled={busy || updateActive || loading || usbTransferActive}
            >
              <Archive size={24} />
              <span>Archives</span>
            </button>
          ) : null}
          {!updatesOnly && !storageOnly ? categories.map((item) => (
            <button
              key={item.id}
              type="button"
              className={category === item.id || ((category === 'recordings' || category === 'imports') && item.id === 'data') ? 'secondary-nav-button secondary-nav-button--active' : 'secondary-nav-button'}
              aria-pressed={category === item.id || ((category === 'recordings' || category === 'imports') && item.id === 'data')}
              onClick={() => changeCategory(item.id)}
              disabled={busy || loading}
            >
              {item.id === 'recordings' ? <Music size={22} /> : <HardDrive size={22} />}
              <span>{item.id === 'data' ? 'Data' : item.label}</span>
            </button>
          )) : updatesOnly ? (
            <button
              type="button"
              className={firmware?.active ? 'secondary-nav-button secondary-nav-button--active' : 'secondary-nav-button'}
              onClick={() => openDialog('firmware')}
              disabled={busy || updateActive || Boolean(firmware?.active) || Boolean(firmware?.pendingAfterReboot) || firmware?.available !== true}
            >
              <Cpu size={22} />
              <span>{firmware?.active ? 'Flashing…' : 'Flash'}</span>
            </button>
          ) : null}
          {updatesOnly ? (
            <button
              type="button"
              className="secondary-nav-button secondary-nav-button--primary"
              onClick={() => openDialog('install')}
              disabled={fileActionsLocked || !isUpdateBundle(category, selected)}
            >
              <HardDrive size={22} />
              <span>Install</span>
            </button>
          ) : null}
          {category === 'storage' ? (
            <>
              <button type="button" className="secondary-nav-button secondary-nav-button--danger" onClick={() => setResetOptions(true)} disabled={fileActionsLocked}>
                <RotateCcw size={26} /><span>Reset</span>
              </button>
              <button
                type="button"
                className="secondary-nav-button secondary-nav-button--danger"
                onClick={() => openDialog('empty-trash')}
                disabled={fileActionsLocked || !storageReport || storageReport.trashSize <= 0}
              >
                <Trash2 size={22} /><span>Empty</span>
              </button>
            </>
          ) : (
            <>
              {updatesOnly ? (
                <button type="button" className="secondary-nav-button secondary-nav-button--primary" onClick={() => openDialog('soft-update')} disabled={fileActionsLocked}>
                  <Download size={22} /><span>Soft Update</span>
                </button>
              ) : (
                <>
                  <button type="button" className="secondary-nav-button" onClick={() => openDialog('rename')} disabled={fileActionsLocked || selectedEntries.length !== 1 || selectedIsVirtualFolder}>
                    <Pencil size={22} /><span>Rename</span>
                  </button>
                  <button type="button" className="secondary-nav-button" onClick={() => openDialog('move')} disabled={fileActionsLocked || selectedEntries.length !== 1 || selectedIsVirtualFolder || category === 'recordings'}>
                    <Move size={22} /><span>Move</span>
                  </button>
                </>
              )}
              <button type="button" className="secondary-nav-button secondary-nav-button--danger" onClick={() => openDialog('delete')} disabled={fileActionsLocked || selectedEntries.length === 0 || selectedIsVirtualFolder}>
                <Trash2 size={22} /><span>Delete</span>
              </button>
              <button type="button" className="secondary-nav-button" onClick={() => openDialog('mkdir')} disabled={fileActionsLocked || category === 'recordings'}>
                <FolderPlus size={22} /><span>New Folder</span>
              </button>
            </>
          )}
          <button type="button" className="secondary-nav-button" onClick={() => void loadFiles()} disabled={fileActionsLocked}>
            <RefreshCw size={22} /><span>Refresh</span>
          </button>
        </SecondaryNav>

        {category !== 'storage' ? <div className="file-browser-bar" role="search">
          <button type="button" className="file-nav-button" onClick={() => navigateHistory(-1)} disabled={fileActionsLocked || pathHistoryIndex === 0} aria-label="Back">
            <ChevronLeft size={24} />
          </button>
          <button type="button" className="file-nav-button" onClick={() => navigateHistory(1)} disabled={fileActionsLocked || pathHistoryIndex >= pathHistory.length - 1} aria-label="Forward">
            <ChevronRight size={24} />
          </button>
          <label className="file-search-field">
            <Search size={22} aria-hidden="true" />
            <span className="sr-only">Search This Folder</span>
            <input
              type="search"
              value={searchQuery}
              onChange={(event) => {
                setSearchQuery(event.target.value);
                setSelectedEntries([]);
              }}
              placeholder={selectedEntries.length > 1 ? `${selectedEntries.length} files selected` : selected?.name || `Search ${currentPath || categoryInfo.label}`}
              disabled={storageLocked}
            />
          </label>
          {category === 'data' ? (
            <button
              type="button"
              className={showHiddenFolders ? 'file-nav-button file-nav-button--active' : 'file-nav-button'}
              onClick={() => setShowHiddenFolders((current) => !current)}
              aria-label={showHiddenFolders ? 'Hide system folders' : 'Reveal system folders'}
              aria-pressed={showHiddenFolders}
            >
              {showHiddenFolders ? <EyeOff size={22} /> : <Eye size={22} />}
            </button>
          ) : <span className="file-nav-spacer" aria-hidden="true" />}
          <button
            type="button"
            className="file-nav-button"
            onClick={() => atVirtualDataRoot ? leaveVirtualDataFolder() : parentPath !== null && navigateTo(parentPath)}
            disabled={fileActionsLocked || (!atVirtualDataRoot && parentPath === null)}
            aria-label={atVirtualDataRoot ? 'Back to Data' : 'Up one folder'}
          >
            <ArrowUp size={23} />
          </button>
        </div> : null}

        <section className={`${updatesOnly ? 'file-manager-panel file-manager-panel--updates' : 'file-manager-panel'}${!currentPath && parentPath === null ? ' file-manager-panel--root' : ''}`}>
          {updatesOnly ? (
            <section className={`firmware-update-card firmware-update-card--${firmware?.state || 'unavailable'}`} aria-live="polite">
              <span className="firmware-update-icon"><Cpu size={29} /></span>
              <div className="firmware-update-copy">
                {firmware?.required || firmware?.pendingAfterReboot ? (
                  <div className="firmware-update-title">
                    <strong>{firmware.required ? 'Required' : 'After Restart'}</strong>
                  </div>
                ) : null}
                <p>{firmware?.message || 'Checking the current Artemis firmware image…'}</p>
                {firmware?.image ? <small>Current image: {firmware.image}</small> : null}
              </div>
            </section>
          ) : null}

          {category === 'updates' && update?.recovery?.detected ? (
            <section className="update-recovery-notice" role="status" aria-live="polite">
              <HardDrive size={29} />
              <div>
                <h2>Previous Update Stopped Safely</h2>
                <p>{update.recovery.message}</p>
              </div>
            </section>
          ) : null}

          {storageLocked ? (
            <div className="file-lock-state">
              <Usb size={48} />
              <h2>{usbTransferActive ? 'Storage Is Connected by USB' : 'User Files Are Unavailable'}</h2>
              <p>{usb?.message || 'Artemis file access is paused to protect the storage while the host computer is using it.'}</p>
              {usbTransferActive ? <p className="file-lock-warning">Eject the Artemis drive on the host computer before finishing USB transfer.</p> : null}
            </div>
          ) : category === 'storage' ? (
            storageReport ? (
              <StorageOverview
                volume={showingArtemisData ? storageReport.dataPartition : storageReport.userVolume}
                title={showingArtemisData ? 'Artemis Data' : 'Your Files'}
              />
            ) : (
              <div className="storage-loading" role="status">
                {storageFailed ? 'Storage Unavailable' : 'Checking Storage…'}
              </div>
            )
          ) : (
            <div className="file-list" data-footswitch-scroll="true" aria-busy={loading}>
              {loading ? (
                <p className="muted-copy">Loading files...</p>
              ) : visibleEntries.length === 0 ? (
                <div className="file-empty-state">
                  <FolderOpen size={44} />
                  <p>{searchQuery ? 'No files match your search.' : category === 'recordings' ? 'No saved recordings yet.' : category === 'updates' ? 'No update bundles found.' : 'This folder is empty.'}</p>
                </div>
              ) : (
                visibleEntries.map((entry) => {
                  const active = selectedEntries.some((selectedEntry) => selectedEntry.path === entry.path);
                  const details = [
                    entry.kind === 'recording' ? 'Recording session' : entry.kind === 'directory' ? 'Folder' : formatFileSize(entry.size),
                    formatFileDate(entry.modifiedAt),
                    isUpdateBundle(category, entry) ? 'Artemis update' : '',
                    entry.presetUsages?.length
                      ? `Used by ${entry.presetUsages.map((usage) => usage.name).join(', ')}`
                      : '',
                  ].filter(Boolean);
                  const iconColor = fileEntryColor(entry);
                  return (
                    <article key={entry.path} className={active ? 'file-row file-row--selected' : 'file-row'}>
                      <button type="button" className="file-select-button" onClick={() => toggleSelectedEntry(entry)} aria-pressed={active}>
                        <span className="file-entry-icon" style={{ color: iconColor.foreground, background: iconColor.background } as CSSProperties}>{fileEntryIcon(entry)}</span>
                        <span className="file-entry-copy">
                          <strong>{entry.name}</strong>
                          <span>{details.join(' · ')}</span>
                        </span>
                      </button>
                      {entry.kind === 'directory' ? (
                        <button type="button" className="file-open-button" onClick={() => navigateTo(entry.path)} disabled={fileActionsLocked}>
                          <FolderOpen size={21} />
                          <span>Open</span>
                        </button>
                      ) : null}
                    </article>
                  );
                })
              )}
            </div>
          )}

        </section>

      </>}

      {resetOptions ? <div className="file-dialog-backdrop file-operation-backdrop"><section className="file-dialog file-operation-dialog" role="dialog" aria-modal="true" aria-labelledby="reset-options-title">
        <h2 id="reset-options-title">Reset Options</h2>
        <div className="file-dialog-actions">
          <button type="button" className="action-button update-dialog-skip" onClick={() => setResetOptions(false)}>Cancel</button>
          <button type="button" className="action-button action-button--danger" aria-label="Delete Houston data" onClick={() => { setResetOptions(false); openDialog('delete-houston-data'); }}>Houston</button>
          <button type="button" className="action-button action-button--danger" aria-label="Factory Reset" onClick={() => { setResetOptions(false); openDialog('factory-reset'); }}>Factory</button>
        </div>
      </section></div> : null}

      {isUpdateDialog ? (
        <UpdateDialog
          title={dialog === 'install' ? 'Install Update?' : dialog === 'soft-update' ? 'Install Soft Update?' : firmware?.required ? 'Firmware Update Required' : 'Reflash Firmware?'}
          onSkip={busy || updateActive ? undefined : () => setDialog(null)}
          action={<ActionButton tone="primary" disabled={busy} onClick={() => void confirmDialog()}>
            {dialog === 'firmware' ? 'Update Firmware' : 'Install Now'}
          </ActionButton>}
        >
          <p>{dialog === 'soft-update' ? 'Artemis will rebuild and restart.' : 'Keep Artemis powered on.'}</p>
        </UpdateDialog>
      ) : dialog ? (
        <div className="file-dialog-backdrop file-operation-backdrop" role="presentation">
          <form
            className="file-dialog file-operation-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="file-dialog-title"
            onSubmit={(event) => {
              event.preventDefault();
              void confirmDialog();
            }}
          >
            <h2 id="file-dialog-title">{dialogTitle}</h2>
            {dialog === 'mkdir' || dialog === 'rename' || dialog === 'move' || dialog === 'archive' ? (
              <input
                className="file-operation-field"
                aria-label={dialog === 'archive' ? 'Backup name' : dialog === 'move' ? 'Destination folder' : 'Name'}
                placeholder={dialog === 'archive' ? 'Backup Name' : dialog === 'move' ? 'Category Root' : 'Name'}
                value={dialogValue}
                onChange={(event) => setDialogValue(event.target.value)}
                autoFocus
                autoComplete="off"
                maxLength={dialog === 'archive' ? 120 : undefined}
              />
            ) : null}
            {dialog === 'delete' ? (
              <>
                <p>
                  {selectedEntries.length > 1
                    ? 'The selected files will be permanently deleted.'
                    : selected?.kind === 'recording'
                      ? 'Permanently deletes the session and all its tracks.'
                      : selected?.kind === 'directory'
                        ? 'Permanently deletes the folder and its contents.'
                        : 'This file will be permanently deleted.'}
                </p>
                {selectedPresetUsages.length > 0 ? (
                  <div className="file-dialog-reference-warning" role="alert">
                    <AlertTriangle size={24} aria-hidden="true" />
                    <div>
                      <strong>Used by Houston Presets</strong>
                      <p>
                        Missing models after deletion in {selectedPresetUsages.map((usage) => usage.name).join(', ')}.
                      </p>
                    </div>
                  </div>
                ) : null}
              </>
            ) : null}
            {dialog === 'empty-trash' ? (
              <p>Permanently deletes {formatFileSize(storageReport?.trashSize ?? 0)} from Trash.</p>
            ) : null}
            {dialog === 'restore' ? (
              <>
                  <p style={{ overflowWrap: 'anywhere' }}>Archive: {dialogValue}</p>
                  {archiveMode === 'restore' ? <p>This replaces all current Artemis user data.</p> : null}
                  {archiveCheck?.requiresFlatten ? <p className="file-dialog-warning">{archiveCheck.legacyCount} legacy routes must be flattened before {archiveMode === 'merge' ? 'merging' : 'restoring'}.</p> : null}
                  {archiveCheck?.skippedPresets?.length ? <details className="file-dialog-warning">
                    <summary>{archiveCheck.skippedPresets.length} incomplete presets and their song entries will be skipped.</summary>
                    <ul>{archiveCheck.skippedPresets.map((preset, index) => <li key={index}>{preset.name}: {preset.reason}</li>)}</ul>
                  </details> : null}
                  {archiveError ? <p className="file-dialog-warning" role="alert">{archiveError}</p> : null}
              </>
            ) : null}
            {dialog === 'delete-houston-data' ? (
              <p className="file-dialog-warning">Houston data will be permanently deleted.</p>
            ) : null}
            {dialog === 'factory-reset' ? (
              <p className="file-dialog-warning">Permanently deletes Houston data, the saved TONE3000 sign-in, recordings, backups, Wi-Fi networks, SSH settings and browser data. Launchpad restarts.</p>
            ) : null}
            <div className="file-dialog-actions">
              <button type="button" className="action-button update-dialog-skip" disabled={archiveChecking} data-osk-dismiss="true" onClick={() => setDialog(null)}>Cancel</button>
              {dialog === 'restore' && archiveMode === 'restore' ? (
                <button type="button" className="action-button" disabled={busy} data-osk-dismiss="true" onClick={() => { setArchiveMode('merge'); setArchiveCheck(null); setArchiveError(''); }}>Merge</button>
              ) : null}
              <button
                type="submit"
                className={`action-button action-button--${dialog === 'delete' || dialog === 'empty-trash' || dialog === 'factory-reset' || dialog === 'delete-houston-data' ? 'danger' : 'primary'}`}
                disabled={busy || (dialog === 'restore' && !dialogValue)}
                data-osk-dismiss="true"
              >
                {dialogAction}
              </button>
            </div>
          </form>
        </div>
      ) : null}
    </FilesContainer>
  );
}

function NetworkButton({ network, selected, busy, onSelect, onForget }: { network: WifiNetwork; selected: boolean; busy: boolean; onSelect: (ssid: string) => void; onForget: (ssid: string) => void }) {
  const details = [
    Number.isFinite(network.signal) && network.signal >= 0 ? `Signal ${network.signal}%` : null,
    network.security && network.security !== '--' ? network.security : 'Open',
  ].filter(Boolean);
  return (
    <div className={`network-row${selected ? ' network-row--selected' : ''}`}>
      <button type="button" className="network-button" aria-pressed={selected} disabled={busy} onClick={() => onSelect(network.ssid)}>
        <span className={`network-button-heading${network.connected ? ' network-button-heading--connected' : ''}`}>
          <strong>{network.ssid}</strong>
          {network.connected ? <span className="network-connected-badge">Connected</span> : null}
        </span>
        <span className="network-details">{details.join(' | ')}</span>
      </button>
      <button type="button" className="network-forget-button" onClick={() => onForget(network.ssid)} disabled={busy}>
        Forget
      </button>
    </div>
  );
}

function useWifiKeyboardPersistence() {
  useEffect(() => {
    const body = document.body;
    body.setAttribute('data-osk-persistent', 'true');
    body.setAttribute('data-osk-keep-controls', 'true');
    return () => {
      body.removeAttribute('data-osk-persistent');
      body.removeAttribute('data-osk-keep-controls');
    };
  }, []);
}

function WifiPage({ setStatus, setup }: { setStatus: (message: string, tone?: StatusTone) => void; setup?: { back: () => void; next: () => void } }) {
  useWifiKeyboardPersistence();
  const [snapshot, setSnapshot] = useState<WifiSnapshot | null>(null);
  const [ssid, setSsid] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [wifiActivity, setWifiActivity] = useState<'idle' | 'scanning' | 'connecting'>('scanning');
  const [forgetTarget, setForgetTarget] = useState('');
  const suppressConnectClick = useRef(false);

  const loadWifi = useCallback(async (showScanning = true) => {
    if (showScanning) setWifiActivity('scanning');
    setBusy(true);
    try {
      const next = await fetchWifi();
      setSnapshot(next);
      const connected = next.networks.find((network) => network.connected);
      if (connected) {
        setSsid(current => current || connected.ssid);
      }
      if (next.error) {
        setStatus(next.error, 'error');
      }
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to load Wi-Fi.', 'error');
    } finally {
      setBusy(false);
      if (showScanning) setWifiActivity('idle');
    }
  }, [setStatus]);

  useEffect(() => {
    void loadWifi();
  }, [loadWifi]);

  const handleConnect = async (selectedSsid = ssid) => {
    const targetSsid = selectedSsid.trim();
    if (!targetSsid || busy) return;
    setWifiActivity('connecting');
    setBusy(true);
    setStatus(`Connecting to ${targetSsid}...`);
    try {
      const result = await connectWifi(targetSsid, password);
      setStatus(result.message || 'Wi-Fi connected.', 'ok');
      setPassword('');
      await loadWifi(false);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to connect to Wi-Fi.', 'error');
    } finally {
      setBusy(false);
      setWifiActivity('idle');
    }
  };

  const handlePortal = async () => {
    dismissOnScreenKeyboard();
    setBusy(true);
    try {
      const result = await openWifiPortal();
      setStatus(result.message || 'Opening Wi-Fi sign-in.', 'ok');
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to open Wi-Fi sign-in.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleForget = async (networkSsid: string) => {
    if (busy) return;
    setBusy(true);
    setStatus(`Forgetting ${networkSsid}...`);
    try {
      const result = await forgetWifi(networkSsid);
      setStatus(result.message || `Forgot ${networkSsid}.`, 'ok');
      setPassword('');
      await loadWifi();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to forget Wi-Fi network.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const connected = Boolean(snapshot?.status.connected);
  const statusLabel = wifiActivity === 'scanning' ? 'Scanning' : wifiActivity === 'connecting' ? 'Connecting' : connected ? 'Connected' : 'Not connected';
  const StatusIcon = wifiActivity !== 'idle' ? LoaderCircle : connected ? Wifi : WifiOff;

  return (
    <>
      {setup && <header className="setup-wifi-header"><button className="action-button" disabled={busy} onClick={setup.back}>Back</button>
        <h1>Wi-Fi Connection</h1><button className="action-button action-button--primary" disabled={busy} onClick={setup.next}>
          {connected ? 'Continue' : 'Continue Offline'}</button></header>}
      <main className="page page--wifi">
      <nav className="secondary-nav library-actions" aria-label="Wi-Fi actions">
        <LibraryAction icon={<RefreshCw />} onClick={() => void loadWifi()} disabled={busy}>Refresh</LibraryAction>
        <LibraryAction
          icon={<Wifi />}
          className="secondary-nav-button--primary"
          onPointerDown={(event) => {
            if (event.pointerType === 'mouse') return;
            event.preventDefault();
            event.currentTarget.setPointerCapture(event.pointerId);
            const selectedSsid = ssid;
            suppressConnectClick.current = true;
            dismissOnScreenKeyboard();
            void handleConnect(selectedSsid);
          }}
          onClick={() => {
            if (suppressConnectClick.current) {
              suppressConnectClick.current = false;
              return;
            }
            dismissOnScreenKeyboard();
            void handleConnect(ssid);
          }}
          disabled={busy || !ssid.trim()}
        >Connect</LibraryAction>
        <LibraryAction icon={<Globe2 />} onClick={() => void handlePortal()}
          disabled={busy || !snapshot?.status.connected} title="Join the network, then open its sign-in page">
          Web Sign-In
        </LibraryAction>
        {snapshot?.status.connected && <LibraryAction icon={<WifiOff />} className="library-action--danger" disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              const result = await disconnectWifi();
              setStatus(result.message || 'Wi-Fi disconnected.', 'ok');
              await loadWifi();
            } catch (error) {
              setStatus(error instanceof Error ? error.message : 'Unable to disconnect Wi-Fi.', 'error');
            } finally { setBusy(false); }
          }}>Disconnect</LibraryAction>}
        <span className="wifi-status-indicator" role="status" data-connected={connected} data-activity={wifiActivity}>
          <StatusIcon aria-hidden="true" /><span>{statusLabel}</span>
        </span>
      </nav>
      <form
        className="wifi-form"
        onSubmit={(event) => {
          event.preventDefault();
          void handleConnect();
        }}
      >
        <div className="wifi-field">
          <label htmlFor="wifi-ssid">SSID</label>
          <input id="wifi-ssid" placeholder="Network name" value={ssid} onChange={(event) => setSsid(event.target.value)} autoComplete="off" />
        </div>
        <div className="wifi-field">
          <label htmlFor="wifi-password">Password</label>
          <input id="wifi-password" placeholder="If required" value={password} onChange={(event) => setPassword(event.target.value)} type={showPassword ? 'text' : 'password'} autoComplete="current-password" />
          <button
            type="button"
            className="wifi-password-toggle"
            onClick={() => setShowPassword((current) => !current)}
            aria-label={showPassword ? 'Hide password' : 'Show password'}
            aria-pressed={showPassword}
          >
            {showPassword ? <EyeOff size={23} /> : <Eye size={23} />}
          </button>
        </div>
      </form>
      <div className="list-panel network-list" data-footswitch-scroll="true">
        {snapshot?.networks.length ? (
          snapshot.networks.map((network) => <NetworkButton key={network.ssid} network={network} selected={network.ssid === ssid} busy={busy} onSelect={setSsid} onForget={setForgetTarget} />)
        ) : (
          <div className="media-empty wifi-empty" role="status">
            <h2>{wifiActivity === 'scanning' ? 'Scanning for Wi-Fi Networks…'
              : !snapshot || snapshot.error ? 'Unable to Scan for Networks' : 'No Networks Found'}</h2>
            {wifiActivity !== 'scanning' && <p>Tap Refresh to scan again.</p>}
          </div>
        )}
      </div>
    </main>
    {forgetTarget && <ConfirmationDialog title="Forget Network?" description={forgetTarget} confirmLabel="Forget" danger icon={<WifiOff />}
      onCancel={() => setForgetTarget('')} onConfirm={() => { void handleForget(forgetTarget); setForgetTarget(''); }} />}
    </>
  );
}

function WifiNetworkRow({ network, onSelect, disabled }: {
  network: WifiNetwork;
  onSelect: () => void;
  disabled: boolean;
}) {
  const signal = network.signal;
  const hasSignal = Number.isFinite(signal) && signal >= 0;
  const SignalIcon = !hasSignal ? Wifi : signal < 25 ? WifiZero : signal < 50 ? WifiLow : signal < 75 ? WifiHigh : Wifi;
  const secured = Boolean(network.security && network.security !== '--');
  return (
    <button type="button" className="wifi-network-row" onClick={onSelect} disabled={disabled}>
      <SignalIcon className="wifi-network-icon" aria-hidden="true" />
      <span className="wifi-network-copy">
        <strong>{network.ssid}</strong>
        <span className={network.connected ? 'wifi-connected' : undefined}>
          {network.connected ? 'Connected' : secured ? 'Secured' : 'Open'}
          {hasSignal ? <span className="sr-only">{`, signal ${signal}%`}</span> : null}
        </span>
      </span>
      <ChevronRight aria-hidden="true" />
    </button>
  );
}

function HoustonWifiPage({ setStatus, dropdown }: {
  setStatus: (message: string, tone?: StatusTone) => void;
  dropdown: boolean;
}) {
  useWifiKeyboardPersistence();
  const [snapshot, setSnapshot] = useState<WifiSnapshot | null>(null);
  const [selection, setSelection] = useState<WifiNetwork | 'manual' | null>(null);
  const [ssid, setSsid] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [activity, setActivity] = useState<'scanning' | 'connecting' | 'disconnecting' | 'forgetting' | null>('scanning');
  const [scanError, setScanError] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const scrollArea = useRef<HTMLElement>(null);
  const busy = activity !== null;
  const manual = selection === 'manual';
  const network = selection === 'manual' ? null : selection;
  const connected = snapshot?.networks.find(candidate => candidate.connected);
  const showPasswordField = manual || Boolean(network?.security && network.security !== '--');
  const targetSsid = network?.ssid ?? ssid.trim();

  useEffect(() => {
    if (window.parent === window) return;
    const root = document.documentElement;
    const receiveViewport = (event: MessageEvent) => {
      if (event.source !== window.parent || event.data?.type !== 'houston-wifi-viewport') return;
      const height = event.data.height;
      if (Number.isFinite(height) && height > 0) {
        root.style.setProperty('--houston-viewport-height', `${height}px`);
      }
    };
    window.addEventListener('message', receiveViewport);
    window.parent.postMessage({ type: 'houston-wifi-viewport-request' }, '*');
    return () => {
      window.removeEventListener('message', receiveViewport);
      root.style.removeProperty('--houston-viewport-height');
    };
  }, []);

  useEffect(() => {
    if (!dropdown || window.parent === window) return;
    const root = document.documentElement;
    const post = (message: object) => window.parent.postMessage(message, '*');
    let lastHeight = -1;
    const syncKeyboardHeight = () => {
      const height = Number.parseFloat(root.style.getPropertyValue('--osk-visible-height')) || 0;
      if (height === lastHeight) return;
      lastHeight = height;
      post({ type: 'houston-wifi-keyboard-height', height });
    };
    const observer = new MutationObserver(syncKeyboardHeight);
    observer.observe(root, { attributes: true, attributeFilter: ['style'] });
    syncKeyboardHeight();
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      if (lastHeight > 0) dismissOnScreenKeyboard();
      else post({ type: 'houston-wifi-close' });
    };
    window.addEventListener('keydown', handleEscape);
    return () => {
      observer.disconnect();
      window.removeEventListener('keydown', handleEscape);
    };
  }, [dropdown]);

  useEffect(() => {
    const page = scrollArea.current;
    if (!page) return;
    const observer = new ResizeObserver(() => {
      const field = document.activeElement;
      if (!(field instanceof HTMLInputElement) || !page.contains(field)) return;
      const viewport = page.getBoundingClientRect();
      const bounds = field.getBoundingClientRect();
      if (bounds.top < viewport.top || bounds.bottom > viewport.bottom) {
        field.scrollIntoView({ block: 'nearest' });
      }
    });
    observer.observe(page);
    return () => observer.disconnect();
  }, []);

  const loadWifi = useCallback(async () => {
    setScanError(false);
    try {
      const next = await fetchWifi();
      setSnapshot(next);
      if (next.error) {
        setScanError(true);
        setStatus(next.error, 'error');
      }
    } catch (error) {
      setScanError(true);
      setStatus(error instanceof Error ? error.message : 'Unable to load Wi-Fi.', 'error');
    }
  }, [setStatus]);

  const scan = useCallback(async () => {
    setActivity('scanning');
    setStatus('');
    await loadWifi();
    setActivity(null);
  }, [loadWifi, setStatus]);

  useEffect(() => {
    void scan();
  }, [scan]);

  const selectNetwork = (next: typeof selection) => {
    setSelection(next);
    setSsid('');
    setPassword('');
    setShowPassword(false);
    setStatus('');
    requestAnimationFrame(() => {
      scrollArea.current?.scrollTo(0, 0);
      heading.current?.focus();
    });
  };

  const changeConnection = async (action: 'connecting' | 'disconnecting' | 'forgetting') => {
    if (busy || (action !== 'disconnecting' && !targetSsid)) return;
    dismissOnScreenKeyboard();
    setActivity(action);
    setStatus('');
    try {
      const result = action === 'connecting' ? await connectWifi(targetSsid, password)
        : action === 'disconnecting' ? await disconnectWifi() : await forgetWifi(targetSsid);
      selectNetwork(null);
      setStatus(result.message || 'Wi-Fi updated.', 'ok');
      await loadWifi();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to update the Wi-Fi connection.', 'error');
    } finally {
      setActivity(null);
    }
  };

  return (
    <main className="page wifi-page" aria-label="Wi-Fi" ref={scrollArea} data-footswitch-scroll="true">
      {selection ? (
        <section className="wifi-join">
          <div className="wifi-join-heading">
            <button type="button" className="wifi-action" data-osk-dismiss="true" disabled={busy}
              onClick={() => selectNetwork(null)}>
              <ChevronLeft aria-hidden="true" /> Networks
            </button>
            <h2 ref={heading} tabIndex={-1}>{manual ? 'Join Another Network' : network?.ssid}</h2>
          </div>
          {network?.connected ? (
            <p className="wifi-connected" role="status">{activity === 'disconnecting' ? 'Disconnecting…' : 'Connected'}</p>
          ) : (
            <form className={manual ? "houston-wifi-form houston-wifi-form--manual" : "houston-wifi-form"} autoComplete="off"
              onSubmit={event => {
                event.preventDefault();
                void changeConnection('connecting');
              }}>
              {manual && <label className="wifi-field">
                Network Name
                <input value={ssid} onChange={event => setSsid(event.target.value)} autoComplete="off"
                  autoCapitalize="off" autoCorrect="off" spellCheck={false} disabled={busy} />
              </label>}
              {showPasswordField && <div className="wifi-field">
                <label htmlFor="wifi-password">Password</label>
                <div className="houston-wifi-password-field">
                  {/* Wi-Fi credentials are handled by the device. Mask the field without triggering browser login UI. */}
                  <input id="wifi-password" value={password} onChange={event => setPassword(event.target.value)}
                    className={showPassword ? undefined : 'houston-wifi-password-masked'}
                    autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} disabled={busy} />
                  <button type="button" className="houston-wifi-password-toggle" disabled={busy}
                    onClick={() => setShowPassword(current => !current)}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}>
                    {showPassword ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
                  </button>
                </div>
              </div>}
              <button type="submit" className="wifi-action wifi-action--primary" data-osk-dismiss="true" disabled={busy || !targetSsid}>
                {activity === 'connecting' ? 'Connecting…' : 'Connect'}
              </button>
            </form>
          )}
          {network && <div className="wifi-network-actions">
            {network.connected && <button type="button" className="wifi-action" disabled={busy}
              onClick={() => void changeConnection('disconnecting')}>Disconnect</button>}
            <button type="button" className="wifi-action" data-osk-dismiss="true" disabled={busy}
              onClick={() => void changeConnection('forgetting')}>
              {activity === 'forgetting' ? 'Forgetting…' : 'Forget Network'}
            </button>
          </div>}
        </section>
      ) : (
        <>
          {connected ? (
            <WifiNetworkRow network={connected} disabled={busy} onSelect={() => selectNetwork(connected)} />
          ) : (
            <div className="wifi-network-row">
              <WifiOff className="wifi-network-icon" aria-hidden="true" />
              <span className="wifi-network-copy">
                <strong>{snapshot?.status.connected ? 'Connected' : snapshot?.status.ok === false || scanError
                  ? 'Wi-Fi status unavailable' : snapshot ? 'Not connected' : 'Checking Wi-Fi…'}</strong>
              </span>
              {snapshot?.status.connected && <button type="button" className="wifi-action" disabled={busy}
                onClick={() => void changeConnection('disconnecting')}>
                {activity === 'disconnecting' ? 'Disconnecting…' : 'Disconnect'}
              </button>}
            </div>
          )}
          <section className="wifi-networks" aria-labelledby="wifi-networks-heading">
            <div className="wifi-section-heading">
              <h2 id="wifi-networks-heading" ref={heading} tabIndex={-1}>Available Networks</h2>
              <button type="button" className="wifi-action" disabled={busy} onClick={() => void scan()}>
                <RefreshCw aria-hidden="true" /> {activity === 'scanning' ? 'Scanning…' : 'Scan Again'}
              </button>
            </div>
            {snapshot?.networks.filter(candidate => !candidate.connected).map(candidate => (
              <WifiNetworkRow key={candidate.ssid} network={candidate} disabled={busy} onSelect={() => selectNetwork(candidate)} />
            ))}
            {!busy && !snapshot?.networks.some(candidate => !candidate.connected) && (
              <p>{scanError ? 'Unable to scan for networks.' : 'No other networks found.'}</p>
            )}
            <button type="button" className="wifi-network-row" disabled={busy} onClick={() => selectNetwork('manual')}>
              <Wifi className="wifi-network-icon" aria-hidden="true" />
              <span className="wifi-network-copy"><strong>Join Another Network</strong></span>
              <ChevronRight aria-hidden="true" />
            </button>
          </section>
        </>
      )}
    </main>
  );
}

function BufferProgressDialog({ frames }: { frames: 32 | 64 }) {
  const title = `Switching to ${frames} Frames`;
  return <UpdateDialog title={title} priority>
    <p role="status">{'Applying and verifying the shared JACK buffer.'}</p>
    <UpdateProgressBar label={title} />
  </UpdateDialog>;
}

const namOptions = [['legacy', 'Legacy', 2], ['single', 'Single', 3], ['lite', 'Lite', 4]] as const;

const systemSections = [
  { id: 'audio', label: 'Audio', tone: 'red', Icon: AudioLines },
  { id: 'hardware', label: 'Hardware', tone: 'green', Icon: Cpu },
  { id: 'network', label: 'Network & SSH', tone: 'blue', Icon: Network },
] as const;

function PowerPage({
  onCalibrationSaved,
  osVersion,
  buildHash,
  version,
  ipAddress,
  footswitch,
  firmwareAvailable,
  busy,
  onRefreshIp,
  onToggleFootswitch,
  onReflashFirmware,
}: {
  version?: string;
  onCalibrationSaved: () => void;
  osVersion?: string | null;
  buildHash?: string | null;
  ipAddress?: string;
  footswitch?: FootswitchStatus | null;
  firmwareAvailable: boolean;
  busy: boolean;
  onRefreshIp: () => void;
  onToggleFootswitch: () => void;
  onReflashFirmware: () => void;
}) {
  const [ssh, setSsh] = useState<SshStatus | null>(null);
  const [sshBusy, setSshBusy] = useState(false);
  const [languagesOpen, setLanguagesOpen] = useState(false);
  const [sshSetup, setSshSetup] = useState(false);
  const [sshPassword, setSshPassword] = useState('');
  const [sshConfirm, setSshConfirm] = useState('');
  const [showSshPassword, setShowSshPassword] = useState(false);
  const [sshChangingPassword, setSshChangingPassword] = useState(false);
  const [sshError, setSshError] = useState('');
  const sshDialog = useRef<HTMLFormElement>(null);
  const [showHash, setShowHash] = useState(false);
  const [section, setSection] = useState<typeof systemSections[number] | null>(null);
  const settingsDialog = useRef<HTMLElement>(null);
  const sectionTrigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (section) settingsDialog.current?.focus();
    else sectionTrigger.current?.focus();
  }, [section]);
  const sshTrigger = useRef<HTMLElement | null>(null);
  const [audioBuffer, setAudioBufferStatus] = useState<AudioBufferStatus | null>(null);
  const [namMode, setSelectedNamMode] = useState<NamMode | null>(null);
  const [modeSaving, setModeSaving] = useState(false);
  const [modeError, setModeError] = useState('');
  useEffect(() => {
    let mounted = true;
    void fetchNamMode().then(({ mode }) => { if (mounted) setSelectedNamMode(mode); })
      .catch(() => { if (mounted) setModeError('Unable to read NAM mode.'); });
    return () => { mounted = false; };
  }, []);
  const changeNamMode = async (mode: NamMode) => {
    setModeSaving(true);
    setModeError('');
    try { setSelectedNamMode((await setNamMode(mode)).mode); }
    catch { setModeError('Unable to save NAM mode.'); }
    finally { setModeSaving(false); }
  };
  const [bufferTarget, setBufferTarget] = useState<32 | 64 | null>(null);
  const [bufferError, setBufferError] = useState('');
  useEffect(() => {
    let cancelled = false;
    void fetchAudioBuffer().then(result => {
      if (!cancelled) setAudioBufferStatus(result);
    }).catch(() => {
      if (!cancelled) { setAudioBufferStatus(null); setBufferError('Unable to load JACK buffer size.'); }
    });
    return () => { cancelled = true; };
  }, []);
  const changeAudioBuffer = async (frames: 32 | 64) => {
    if (bufferTarget !== null || (audioBuffer?.activeFrames === frames && audioBuffer.selectedFrames === frames)) return;
    setBufferTarget(frames);
    setBufferError('');
    try {
      await waitForUiPaint();
      setAudioBufferStatus(await setAudioBuffer(frames));
    } catch (error) {
      setBufferError(error instanceof Error ? error.message : 'Unable to change JACK buffer size.');
      setAudioBufferStatus(await fetchAudioBuffer().catch(() => null));
    } finally {
      setBufferTarget(null);
    }
  };
  const [temperature, setTemperature] = useState<number | null>(null);
  const [temperatureUnavailable, setTemperatureUnavailable] = useState(false);
  const openSshSetup = (changingPassword: boolean) => {
    sshTrigger.current = document.activeElement as HTMLElement;
    setSshChangingPassword(changingPassword); setSshError(''); setSshSetup(true);
  };
  const closeSshSetup = () => {
    dismissOnScreenKeyboard();
    setSshSetup(false); setSshPassword(''); setSshConfirm(''); setShowSshPassword(false); setSshError('');
    requestAnimationFrame(() => {
      if (sshTrigger.current?.isConnected && !sshTrigger.current.matches(':disabled')) sshTrigger.current.focus();
      else settingsDialog.current?.focus();
    });
  };
  useEffect(() => { if (sshSetup) sshDialog.current?.focus(); }, [sshSetup]);
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof window.setTimeout> | undefined;
    const poll = async () => {
      try {
        const result = await fetchSystemTemperature();
        if (!cancelled) {
          setTemperature(typeof result.temperatureC === 'number' && Number.isFinite(result.temperatureC) ? result.temperatureC : null);
          setTemperatureUnavailable(false);
        }
      } catch {
        if (!cancelled) { setTemperature(null); setTemperatureUnavailable(true); }
      }
      if (!cancelled) timer = window.setTimeout(poll, 1000);
    };
    void poll();
    return () => { cancelled = true; if (timer !== undefined) window.clearTimeout(timer); };
  }, []);
  useEffect(() => { void fetchSshStatus().then(result => setSsh(result.ssh)).catch(() => setSshError('Unable to load SSH settings.')); }, []);
  const changeSsh = async (action: 'enable' | 'disable') => {
    if (action === 'enable' && sshPassword !== sshConfirm) { setSshError('Passwords do not match.'); return; }
    setSshBusy(true); setSshError('');
    try {
      const result = await changeSshAccess(action, action === 'enable' ? sshPassword : '');
      setSsh(result.ssh);
      if (action === 'enable') closeSshSetup();
    }
    catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to change SSH access.';
      try { const result = await fetchSshStatus(); setSsh(result.ssh); setSshError(`${message} Check SSH status before retrying.${action === 'enable' ? ' The password may have changed.' : ''}`); }
      catch { setSsh(null); setSshError(`${message} SSH status is unknown; reopen System to check it before retrying.`); }
    }
    finally { setSshBusy(false); }
  };
  const [calibrating, setCalibrating] = useState(false);
  const firmwareActive = Boolean(footswitch?.enabled && footswitch.listenerActive && !footswitch.suspended);
  const cpuReading = <span className={temperature === null ? '' : temperature >= 70 ? 'temperature-reading--hot' : temperature >= 60 ? 'temperature-reading--warm' : 'temperature-reading--cool'}>{temperature === null ? (temperatureUnavailable ? 'Unavailable' : 'Loading…') : `${temperature.toFixed(1)}°C`}</span>;
  const modeLabel = namOptions.find(([mode]) => mode === namMode)?.[1];
  const frames = audioBuffer?.activeFrames ?? audioBuffer?.selectedFrames;
  const primaryIpAddress = ipAddress?.trim().split(/\s+/)[0];

  if (calibrating) return <LedCalibrationPage onClose={saved => {
    setCalibrating(false);
    if (saved) onCalibrationSaved();
  }} />;

  return (
    <main className="page page--power">
      <div className="system-content" data-footswitch-scroll="true" inert={section !== null}>
        <div className="system-panel">
          <div className="system-summary slide-heading">
            <span className="icon-badge slide-brand-badge" aria-hidden="true">A</span>
            <div className="tile-copy">
              <h2>Artemis-OS</h2>
              <button type="button" className="slide-version-pill system-version" disabled={!buildHash}
                aria-pressed={showHash} aria-description="Toggle Build Hash" onClick={() => setShowHash(value => !value)}>
                {showHash && buildHash ? buildHash : <>Version {osVersion || 'unknown'}</>}
              </button>
            </div>
          </div>
          <div className="system-summary slide-heading">
            <span className="icon-badge slide-brand-badge" aria-hidden="true">L</span>
            <div className="tile-copy">
              <h2>Launchpad</h2>
              <span className="slide-version-pill">Version {version || 'unknown'}</span>
            </div>
          </div>
          <div className="category-choices system-choices">
            {systemSections.map(item => <div key={item.id} className="system-choice">
              <button type="button" className="category-choice" data-tone={item.tone} aria-haspopup="dialog"
                aria-describedby={`system-${item.id}-summary`}
                onClick={event => { sectionTrigger.current = event.currentTarget; setSection(item); }}>
                <span className="category-choice-icon"><item.Icon aria-hidden="true" /></span>
                <span className="category-choice-label">{item.label}</span>
              </button>
              {item.id === 'audio' && <div id="system-audio-summary" className="system-choice-summary">
                {frames ? `${frames} Frames` : bufferError ? 'Unavailable' : 'Loading…'}, {modeLabel ?? (modeError ? 'Unavailable' : 'Loading…')}
              </div>}
              {item.id === 'hardware' && <div id="system-hardware-summary" className="system-choice-summary system-readings">
                Firmware {firmwareActive
                  ? <Check data-active="true" role="img" aria-label="Active" size={32} strokeWidth={4} />
                  : <span data-active="false">Inactive</span>}
                <span>CPU {cpuReading}</span>
              </div>}
              {item.id === 'network' && <button type="button" className="system-choice-summary system-refresh"
                aria-label="Refresh IP" disabled={busy} onClick={onRefreshIp}>
                <span id="system-network-summary">{primaryIpAddress || 'Refresh IP'}</span>
                <RefreshCw size={28} aria-hidden="true" />
              </button>}
            </div>)}
          </div>
        </div>
      </div>
      {section && <div className="file-dialog-backdrop" inert={sshSetup || bufferTarget !== null}>
        <section ref={settingsDialog} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="system-section-title"
          className={`file-dialog system-tile system-tile--${section.id}`} data-tone={section.tone}
          onKeyDown={event => {
            if (event.key === 'Escape') setSection(null);
            if (event.key !== 'Tab') return;
            const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:enabled')];
            const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
            if (index < 0 || (event.shiftKey ? index === 0 : index === buttons.length - 1)) {
              event.preventDefault();
              buttons[event.shiftKey ? buttons.length - 1 : 0]?.focus();
            }
          }}>
          <header className="system-tile-header">
            <h2 id="system-section-title" className="system-tile-heading">
              <span className="category-choice-icon"><section.Icon aria-hidden="true" /></span>{section.label}
            </h2>
            {section.id === 'audio' && <span id="jack-buffer-label">JACK Buffer Size</span>}
            {section.id === 'hardware' && <dl className="system-readings">
              <div><dt>Firmware</dt><dd data-active={firmwareActive}>{firmwareActive ? 'Active' : 'Inactive'}</dd></div>
              <div><dt>CPU Temp</dt><dd>{cpuReading}</dd></div>
            </dl>}
            {section.id === 'network' && <dl className="system-readings">
              <div>
                <dt>SSH Access</dt>
                <dd data-active={!sshBusy && ssh?.available ? ssh.enabled : undefined}>
                  {sshBusy ? 'Updating…' : !ssh ? 'Unknown' : !ssh.available ? 'Unavailable' : ssh.enabled ? 'Enabled' : 'Disabled'}
                </dd>
              </div>
            </dl>}
          </header>
          {section.id === 'audio' && <>
            <div className="system-controls audio-buffer-options" role="group" aria-labelledby="jack-buffer-label" aria-description="Changes apply immediately.">
              {([32, 64] as const).map(frames => <LibraryAction key={frames}
                className={audioBuffer?.activeFrames === frames ? 'secondary-nav-button--active' : undefined}
                aria-pressed={audioBuffer?.activeFrames === frames}
                disabled={busy || bufferTarget !== null || !audioBuffer?.available}
                onClick={() => void changeAudioBuffer(frames)}>{frames} Frames{frames === 32 ? ' (Default)' : ''}</LibraryAction>)}
            </div>
            {bufferError ? <p role="alert">{bufferError}</p> : audioBuffer && !audioBuffer.available ? <p role="status">The managed JACK server is unavailable.</p> : null}
            <h2 id="system-nam-label" className="system-tile-heading system-nam-heading">
              <span className="category-choice-icon"><NamIcon /></span>Houston NAM Mode
            </h2>
            {modeError && <p role="alert">{modeError}</p>}
            <div className="system-controls" role="group" aria-labelledby="system-nam-label">
              {namOptions.map(([mode, label, count]) =>
                <LibraryAction key={mode} aria-pressed={namMode === mode}
                  aria-description={`${count} captures per loop${mode === 'legacy' ? ' (default)' : ''}`}
                  className={namMode === mode ? 'secondary-nav-button--active' : undefined}
                  disabled={busy || modeSaving || (namMode === null && !modeError)} onClick={() => void changeNamMode(mode)}>{label}</LibraryAction>)}
            </div>
          </>}
          {section.id === 'hardware' && <>
            <div className="system-controls">
              <LibraryAction icon={<Power aria-hidden="true" />} className={footswitch?.enabled ? 'library-action--danger' : 'secondary-nav-button--primary'} onClick={onToggleFootswitch} disabled={busy || !footswitch}>
                {footswitch?.enabled ? 'Disable UART' : 'Enable UART'}
              </LibraryAction>
              <LibraryAction icon={<Cpu aria-hidden="true" />} onClick={onReflashFirmware} disabled={busy || !firmwareAvailable}>
                Reflash Firmware
              </LibraryAction>
            </div>
          </>}
          {section.id === 'network' && <>
            <div className="system-controls">
              <LibraryAction icon={<Power aria-hidden="true" />} className={ssh?.enabled ? 'library-action--danger' : 'secondary-nav-button--primary'} disabled={busy || sshBusy || !ssh?.available} onClick={() => { if (ssh?.enabled) void changeSsh('disable'); else openSshSetup(false); }}>
                {ssh?.enabled ? 'Disable SSH' : 'Enable SSH'}
              </LibraryAction>
              <LibraryAction icon={<RefreshCw aria-hidden="true" />} onClick={onRefreshIp} disabled={busy}>Refresh IP</LibraryAction>
            </div>
            <div className="system-network-details">
              {primaryIpAddress ? <div className="system-addresses">{primaryIpAddress}</div> : null}
              <div className="system-network-notes">
                {ssh?.enabled && ssh.disabledOnBoot ? <p>SSH turns off after restart.</p> : null}
                {ssh?.enabled && ssh.mode === 'development' ? <p>Set your own SSH password.</p> : null}
                {sshError && !sshSetup ? <p role="alert">{sshError}</p> : null}
              </div>
            </div>
            {ssh?.enabled && <div className="system-controls system-password-controls">
              <LibraryAction icon={<KeyRound aria-hidden="true" />} disabled={busy || sshBusy} onClick={() => openSshSetup(true)}>Change SSH Password</LibraryAction>
            </div>}
          </>}
          <div className="system-controls">
            <LibraryAction onClick={() => setSection(null)}>Close</LibraryAction>
          </div>
        </section>
      </div>}
      {bufferTarget !== null && <BufferProgressDialog frames={bufferTarget} />}
      {sshSetup ? <div className="file-dialog-backdrop ssh-dialog-backdrop">
        <form ref={sshDialog} tabIndex={-1} className="file-dialog ssh-dialog" role="dialog" aria-modal="true" aria-labelledby="ssh-setup-title"
          data-osk-persistent="true" data-osk-keep-controls="true"
          onSubmit={event => { event.preventDefault(); if (!sshBusy) void changeSsh('enable'); }}
          onKeyDown={event => {
            if (event.key === 'Escape' && !sshBusy) { event.preventDefault(); closeSshSetup(); }
            if (event.key === 'Tab') {
              const controls = Array.from(sshDialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled)') ?? []);
              const first = controls[0], last = controls[controls.length - 1];
              if (event.shiftKey && (document.activeElement === first || document.activeElement === sshDialog.current)) { event.preventDefault(); last?.focus(); }
              else if (!event.shiftKey && (document.activeElement === last || document.activeElement === sshDialog.current)) { event.preventDefault(); first?.focus(); }
            }
          }}>
          <h2 id="ssh-setup-title">{sshChangingPassword ? 'Change SSH Password' : 'Enable SSH'}</h2>
          <div className="ssh-dialog-body">
            <p id="ssh-password-help">Choose a password of at least {ssh?.minimumPasswordLength ?? 6} characters for <code>{ssh?.username || 'dev'}</code>. It also applies to sudo and su. No reboot is needed.</p>
            <div className="ssh-password-fields">
              <label>Password<span className="ssh-password-field"><input type={showSshPassword ? 'text' : 'password'} autoComplete="new-password" aria-describedby="ssh-password-help" disabled={sshBusy} value={sshPassword} onChange={event => setSshPassword(event.target.value)} /><button type="button" className="ssh-password-toggle" disabled={sshBusy} aria-label={showSshPassword ? 'Hide passwords' : 'Show passwords'} aria-pressed={showSshPassword} onClick={() => setShowSshPassword(value => !value)}>{showSshPassword ? <EyeOff size={32} /> : <Eye size={32} />}</button></span></label>
              <label>Confirm Password<span className="ssh-password-field"><input type={showSshPassword ? 'text' : 'password'} autoComplete="new-password" disabled={sshBusy} value={sshConfirm} onChange={event => setSshConfirm(event.target.value)} /></span></label>
            </div>
            {sshError ? <p className="ssh-dialog-error" role="alert">{sshError}</p> : null}
          </div>
          <div className="system-controls">
            <LibraryAction disabled={sshBusy} onClick={closeSshSetup}>Cancel</LibraryAction>
            <LibraryAction type="submit" className="secondary-nav-button--primary" disabled={sshBusy || !ssh?.available || !sshPassword || !sshConfirm}>
              {sshBusy ? 'Saving…' : sshChangingPassword ? 'Change Password' : 'Enable SSH'}
            </LibraryAction>
          </div>
        </form>
      </div> : null}
      {languagesOpen && <LanguageDialog onClose={() => setLanguagesOpen(false)} />}
      <nav className="secondary-nav library-actions" aria-label="System actions" inert={section !== null}>
        <LibraryAction icon={<SlidersHorizontal aria-hidden="true" />} disabled={busy} onClick={() => setCalibrating(true)}>
          Calibrate LEDs
        </LibraryAction>
        <RecoveryActions system busy={busy} />
        <LibraryAction icon={<Languages aria-hidden="true" />} onClick={() => setLanguagesOpen(true)} disabled={busy}>
          Languages
        </LibraryAction>
      </nav>
    </main>
  );
}

function UpdateProgressOverlay({
  update, manualFirmware, actionBusy, actionError, onSkip, onDone, onRetry, onReboot, onFlashFirmware,
}: {
  update: UpdateStatus | null;
  manualFirmware: boolean;
  actionBusy: boolean;
  actionError: string;
  onSkip: () => void;
  onDone: () => void;
  onRetry: () => void;
  onReboot: () => void;
  onFlashFirmware: () => void;
}) {
  if (!update) return null;

  const firmware = update.firmware;
  const softwareActive = update.active || ['starting', 'installing', 'updating', 'building', 'rebooting'].includes(update.state);
  const firmwareFlow = firmware?.active || (!softwareActive && (manualFirmware || firmware?.required || firmware?.state === 'failed'));
  const active = firmwareFlow ? firmware.active : softwareActive;
  const softUpdate = update.kind === 'soft';
  let title: string;
  let message: string | undefined;
  let action: ReactNode;
  let firmwareError: string | undefined;

  if (firmwareFlow) {
    const failed = firmware.state === 'failed';
    title = active ? 'Updating Firmware' : failed ? 'Firmware Update Failed' : firmware.required ? 'Firmware Update Required' : 'Reflash Firmware?';
    message = active || (manualFirmware && !firmware.required && !failed)
      ? 'Keep Artemis powered on.'
      : failed ? 'Try flashing the firmware again.' : 'Update firmware to open Houston.';
    firmwareError = failed || !firmware.available ? firmware.message : undefined;
    if (!active) {
      action = <ActionButton tone="primary" onClick={onFlashFirmware} disabled={actionBusy || !firmware.available || firmware.pendingAfterReboot}>
        {failed ? 'Try Again' : 'Update Firmware'}
      </ActionButton>;
    }
  } else if (active) {
    title = update.state === 'rebooting' ? 'Restarting Artemis' : softUpdate ? 'Installing Soft Update' : 'Installing Update';
    message = 'Keep Artemis powered on.';
  } else if (update.rebootRequired) {
    title = 'Update Ready';
    message = 'Restart to finish installing.';
    action = <ActionButton tone="primary" onClick={onReboot} disabled={actionBusy}>Restart Artemis</ActionButton>;
  } else if (update.state === 'failed') {
    title = softUpdate ? 'Soft Update Failed' : 'Update Failed';
    message = 'Try installing the update again.';
    if (!softUpdate) action = <ActionButton tone="primary" onClick={onRetry} disabled={actionBusy}>Try Again</ActionButton>;
  } else if (update.recovery?.detected) {
    title = 'Update Interrupted';
    message = 'Artemis restored the previous system.';
  } else if (update.release?.detected || update.softUpdateCompleted) {
    title = update.release?.detected ? update.release.title : 'Update Complete';
    if (update.release?.changes.length) {
      return <ReleaseNotesDialog release={update.release} onDone={onDone} />;
    }
    action = <ActionButton tone="primary" onClick={onDone} disabled={actionBusy}>Done</ActionButton>;
  } else if (update.state === 'succeeded') {
    title = 'Update Complete';
  } else {
    return null;
  }

  const progress = !firmwareFlow && update.progressAvailable && update.progress !== null ? update.progress : undefined;

  return (
    <UpdateDialog title={title} onSkip={active || actionBusy ? undefined : onSkip} action={action} priority>
      {message ? <p role="status">{message}</p> : null}
      {active || actionBusy ? <UpdateProgressBar label={title} progress={active ? progress : undefined} /> : null}
      {actionError || firmwareError ? <p className="update-dialog-error" role="alert">{actionError || firmwareError}</p> : null}
    </UpdateDialog>
  );
}

function PowerOptions({ onChoose, onClose }: {
  onChoose: (action: SystemPowerAction) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  return <dialog ref={dialog} className="file-dialog power-options" aria-modal="true" aria-label="Power Options"
    onCancel={event => { event.preventDefault(); onClose(); }}
    onClick={event => {
      if (event.target !== event.currentTarget) return;
      const rect = event.currentTarget.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose();
    }}>
    <div className="power-options-row">
      <button type="button" onClick={() => onChoose('shutdown')}><Power aria-hidden="true" />Shut Down</button>
      <button type="button" onClick={() => onChoose('restart')}><RotateCcw aria-hidden="true" />Restart</button>
      <button type="button" onClick={() => onChoose('restart-kiosk')}><RefreshCw aria-hidden="true" />Restart Launchpad</button>
    </div>
  </dialog>;
}

function PowerDialog({
  dialog,
  busy,
  onCancel,
  onConfirm,
}: {
  dialog: SystemPowerAction;
  busy: boolean;
  onCancel: () => void;
  onConfirm: (action: SystemPowerAction) => void;
}) {
  const shutdown = dialog === 'shutdown';
  const restartLaunchpad = dialog === 'restart-kiosk';
  const title = shutdown ? 'Shut Down Artemis?' : restartLaunchpad ? 'Restart Launchpad?' : 'Restart Artemis?';
  const description = shutdown
    ? 'Artemis will safely shut down. Any unsaved work will be lost.'
    : restartLaunchpad
      ? 'The Artemis interface will briefly disappear and reopen.'
      : 'Artemis will restart. Any unsaved work will be lost.';

  return (
    <ConfirmationDialog
      title={title}
      description={description}
      icon={shutdown ? <Power size={30} aria-hidden="true" /> : restartLaunchpad ? <RefreshCw size={30} aria-hidden="true" /> : <RotateCcw size={30} aria-hidden="true" />}
      confirmLabel={shutdown ? 'Shut Down' : restartLaunchpad ? 'Restart Launchpad' : 'Restart'}
      danger={shutdown}
      busy={busy}
      onCancel={onCancel}
      onConfirm={() => onConfirm(dialog)}
    />
  );
}

function OfflineWebsiteDialog({
  message,
  onCancel,
  onOpenWifi,
}: {
  message: string;
  onCancel: () => void;
  onOpenWifi: () => void;
}) {
  return (
    <div className="file-dialog-backdrop recovery-dialog-backdrop" role="presentation">
      <section className="file-dialog power-dialog confirmation-dialog" role="alertdialog" aria-modal="true" aria-labelledby="offline-website-title" aria-describedby="offline-website-description">
        <div className="power-dialog-heading">
          <Wifi aria-hidden="true" />
          <div>
            <h2 id="offline-website-title">Connect to Wi-Fi</h2>
            <p id="offline-website-description">{message}</p>
          </div>
        </div>
        <div className="file-dialog-actions">
          <ActionButton onClick={onCancel}>Not Now</ActionButton>
          <ActionButton icon={<Wifi size={22} />} tone="primary" onClick={onOpenWifi}>Wi-Fi Settings</ActionButton>
        </div>
      </section>
    </div>
  );
}

const diagnosticLabels: Record<string, string> = {
  houstonBackendLog: 'Houston Backend Log',
  houstonStartupLog: 'Houston Startup Log',
  chromiumLogTail: 'Chromium Log',
  chromiumLogError: 'Chromium Log Error',
  recentBrowserEvents: 'Recent Browser Events',
  activeDownloads: 'Active Downloads',
  browser: 'Launchpad Browser Process',
  versions: 'Software Versions',
};

function CrashReporterDialog({ report, onDismiss }: { report: CrashReport; onDismiss: () => void }) {
  // Decide once per report so polling cannot collapse an open dialog.
  const [open, setOpen] = useState(() => !report.earlierSession);
  const [issue, setIssue] = useState(false);
  const occurred = new Date(report.occurredAt * 1000);
  const issueUrl = 'https://github.com/Trinity-Labs-Engineering/artemis-os-community/issues/new?' + new URLSearchParams({
    template: 'bug_report.yml',
    involves: report.runtime,
    title: `[BUG] Artemis ${report.runtime}: ${report.reason}`,
    description: report.message,
    'error-messages': `${report.reason}\nRecorded: ${occurred.toUTCString()}\nReport ID: ${report.id}`,
  });
  if (!open) return <button className="previous-crash" onClick={() => setOpen(true)}>View Earlier Crash Report</button>;
  const saveReport = () => {
    const payload = new Blob([`${JSON.stringify(report, null, 2)}\n`], { type: 'application/json' });
    const url = URL.createObjectURL(payload);
    const link = document.createElement('a');
    link.href = url;
    link.download = `artemis-crash-${report.id}.json`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return (
    <div className="file-dialog-backdrop recovery-dialog-backdrop" role="presentation">
      <section className="file-dialog crash-dialog" role="alertdialog" aria-modal="true" aria-labelledby="crash-report-title" aria-describedby="crash-report-description">
        <div className="power-dialog-heading">
          <AlertTriangle aria-hidden="true" />
          <div>
            <h2 id="crash-report-title">Crash Reporter</h2>
            <p id="crash-report-description">{report.message}</p>
          </div>
        </div>
        <p className="crash-time">{report.app} · {occurred.toLocaleString()}</p>
        {issue ? <div className="crash-issue">
          <QRCodeSVG value={issueUrl} title="GitHub Issue Draft" size={240} marginSize={4} />
          <div><h3>Report on GitHub</h3><p>Scan with your phone, sign in to GitHub and describe what happened. The draft includes the incident time, trigger and report ID.</p>
          <p>Without repository access, use Save Report to share the file with support.</p></div>
        </div> : <details className="crash-report-detail">
          <summary>Technical Details</summary>
          <h3>Recovery Trigger</h3>
          <pre>{report.reason} · {report.id}{'\n'}{report.detail}</pre>
          {report.reason === 'heartbeat_lost' && <p>The screen stopped checking in. The underlying cause is unknown.</p>}
          {Object.entries(report.diagnostics || {})
            .sort(([a], [b]) => Number(b.startsWith('houston')) - Number(a.startsWith('houston')))
            .map(([name, value]) => (
              <div key={name}>
                <h3>{diagnosticLabels[name] || name}</h3>
                <pre>{typeof value === 'string' ? value || 'Empty log' : JSON.stringify(value, null, 2)}</pre>
              </div>
            ))}
        </details>}
        <div className="file-dialog-actions">
          <ActionButton icon={<Download />} onClick={saveReport}>Save Report</ActionButton>
          <ActionButton icon={<Globe2 />} onClick={() => setIssue(!issue)}>{issue ? 'Back to Details' : 'Report on GitHub'}</ActionButton>
          <ActionButton icon={<ArrowRight />} tone="primary" onClick={onDismiss}>Continue in Launchpad</ActionButton>
        </div>
      </section>
    </div>
  );
}

function PowerProgressOverlay({ status }: { status: SystemPowerStatus }) {
  const shutdown = status.action === 'shutdown';
  const restartLaunchpad = status.action === 'restart-kiosk';
  return (
    <aside className="power-progress-overlay" role="status" aria-live="assertive" aria-label={shutdown ? 'Shutting down Artemis' : restartLaunchpad ? 'Restarting Launchpad' : 'Restarting Artemis'}>
      <div className="power-progress-icon" aria-hidden="true">
        {shutdown ? <Power size={48} /> : restartLaunchpad ? <RefreshCw size={48} /> : <RotateCcw size={48} />}
      </div>
      <h2>{shutdown ? 'Shutting Down…' : restartLaunchpad ? 'Restarting Launchpad…' : 'Restarting…'}</h2>
      <p>{status.message || (shutdown ? 'Shutting down Artemis…' : restartLaunchpad ? 'Restarting Launchpad…' : 'Restarting Artemis…')}</p>
    </aside>
  );
}

function announcementReady(update: UpdateStatus) {
  return Boolean(update.release?.detected || update.softUpdateCompleted)
    && !update.active && !update.firmware?.active && !update.firmware?.required;
}

function useDeviceUpdates(setStatus: (message: string, tone?: StatusTone, source?: 'houston') => void) {
  const [updateStatus, setUpdateStatus] = useState<UpdateStatus | null>(null);
  const [updateDismissed, setUpdateDismissed] = useState(false);
  const [updateActionBusy, setUpdateActionBusy] = useState(false);
  const [updateActionError, setUpdateActionError] = useState('');
  const [manualFirmware, setManualFirmware] = useState(false);
  const previousUpdateStateRef = useRef<UpdateStatus['state']>('idle');
  const previousFirmwareStateRef = useRef('idle');
  const previousRecoveryRef = useRef(false);
  const displayedRelease = useRef<UpdateStatus['release']>(null);
  const previousReleaseRef = useRef(false);
  const refreshUpdateStatus = useCallback(async () => {
    try {
      const result = await fetchUpdateStatus();
      if (result.update.release && !displayedRelease.current && !document.hidden
          && announcementReady(result.update) && !result.update.recovery?.detected) {
        const claim = await claimReleaseNotes();
        if (claim.release) displayedRelease.current = claim.release;
      }
      result.update.release = displayedRelease.current;
      if (result.update.state === 'failed' && previousUpdateStateRef.current !== 'failed') {
        setUpdateDismissed(false);
        setStatus(
          result.update.kind === 'soft'
            ? 'Soft update failed — review the Git and build details.'
            : 'Update failed — review the RAUC details and tap Reattempt update.',
          'error',
        );
      }
      const firmwareState = result.update.firmware?.state || 'unavailable';
      const recovery = Boolean(result.update.recovery?.detected);
      if (recovery && !previousRecoveryRef.current) {
        setUpdateDismissed(false);
        setStatus(result.update.recovery?.message || 'The update did not complete.', 'error');
      }
      const softUpdateCompleted = Boolean(result.update.softUpdateCompleted);
      const release = announcementReady(result.update);
      if (release && !previousReleaseRef.current) {
        setUpdateDismissed(false);
        setStatus(
          softUpdateCompleted
            ? 'Soft update installed successfully. Artemis has restarted with the latest Git changes.'
            : 'Artemis updated successfully.',
          'ok',
        );
      }
      if (firmwareState === 'failed' && previousFirmwareStateRef.current !== 'failed') {
        setUpdateDismissed(false);
        setStatus('STM32 firmware flashing failed. Tap Try Again in the firmware dialog.', 'error');
      } else if (result.update.firmware?.required && !result.update.firmware.active && previousFirmwareStateRef.current !== firmwareState) {
        setUpdateDismissed(false);
        setStatus('STM32 firmware needs to be brought into sync with this system.', 'error', 'houston');
      } else if (firmwareState === 'succeeded' && previousFirmwareStateRef.current !== 'succeeded') {
        setStatus('STM32 firmware updated successfully.', 'ok');
      }
      previousUpdateStateRef.current = result.update.state;
      previousFirmwareStateRef.current = firmwareState;
      previousRecoveryRef.current = recovery;
      previousReleaseRef.current = release;
      setUpdateStatus(result.update);
      return result.update;
    } catch {
      // The Files page remains usable on development images without RAUC.
      return null;
    }
  }, [setStatus]);

  useEffect(() => {
    void refreshUpdateStatus();
    const delay = updateStatus?.active || updateStatus?.firmware?.active ? 450 : 5000;
    const timer = window.setInterval(() => void refreshUpdateStatus(), delay);
    return () => window.clearInterval(timer);
  }, [refreshUpdateStatus, updateStatus?.active, updateStatus?.firmware?.active]);

  const startRaucUpdate = useCallback(async (path: string) => {
    const result = await installUpdateBundle(path);
    previousUpdateStateRef.current = result.update.state;
    previousFirmwareStateRef.current = result.update.firmware?.state || 'unavailable';
    previousRecoveryRef.current = Boolean(result.update.recovery?.detected);
    previousReleaseRef.current = announcementReady(result.update);
    setUpdateStatus(result.update);
    setUpdateDismissed(false);
    setStatus(result.message || 'Update installation started.', 'ok');
    return result;
  }, [setStatus]);

  const startFirmwareUpdate = useCallback(async () => {
    const result = await flashFirmware();
    previousUpdateStateRef.current = result.update.state;
    previousFirmwareStateRef.current = result.update.firmware?.state || 'unavailable';
    previousRecoveryRef.current = Boolean(result.update.recovery?.detected);
    previousReleaseRef.current = announcementReady(result.update);
    setUpdateStatus(result.update);
    setStatus(result.message || 'STM32 firmware flashing started.', 'ok');
    return result;
  }, [setStatus]);

  const startGitSoftUpdate = useCallback(async () => {
    const result = await startSoftUpdate();
    previousUpdateStateRef.current = result.update.state;
    previousFirmwareStateRef.current = result.update.firmware?.state || 'unavailable';
    previousRecoveryRef.current = Boolean(result.update.recovery?.detected);
    previousReleaseRef.current = announcementReady(result.update);
    setUpdateStatus(result.update);
    setUpdateDismissed(false);
    setStatus(result.message || 'Soft update started. Artemis will restart automatically.', 'ok');
    return result;
  }, [setStatus]);

  const flashFirmwareFromOverlay = useCallback(async () => {
    setUpdateActionBusy(true);
    setUpdateActionError('');
    try {
      await startFirmwareUpdate();
      setManualFirmware(false);
    } catch (error) {
      setUpdateActionError(error instanceof Error ? error.message : 'Unable to start the firmware update.');
    } finally {
      setUpdateActionBusy(false);
    }
  }, [startFirmwareUpdate]);

  const retryRaucUpdate = useCallback(async () => {
    setUpdateActionBusy(true);
    setUpdateActionError('');
    try {
      const result = await retryUpdateBundle();
      previousUpdateStateRef.current = result.update.state;
      previousFirmwareStateRef.current = result.update.firmware?.state || 'unavailable';
      previousRecoveryRef.current = Boolean(result.update.recovery?.detected);
      previousReleaseRef.current = announcementReady(result.update);
      setUpdateStatus(result.update);
      setStatus(result.message || 'Update reattempt started.', 'ok');
    } catch (error) {
      setUpdateActionError(error instanceof Error ? error.message : 'Unable to retry the update.');
    } finally {
      setUpdateActionBusy(false);
    }
  }, [setStatus]);

  const rebootIntoUpdate = useCallback(async () => {
    setUpdateActionBusy(true);
    setUpdateActionError('');
    try {
      const result = await requestUpdateReboot();
      previousUpdateStateRef.current = result.update.state;
      previousFirmwareStateRef.current = result.update.firmware?.state || 'unavailable';
      previousRecoveryRef.current = Boolean(result.update.recovery?.detected);
      previousReleaseRef.current = announcementReady(result.update);
      setUpdateStatus(result.update);
      setStatus(result.message || 'Restarting Artemis into the installed update.', 'ok');
    } catch (error) {
      setUpdateActionError(error instanceof Error ? error.message : 'Unable to restart Artemis.');
    } finally {
      setUpdateActionBusy(false);
    }
  }, [setStatus]);

  const skipUpdateOverlay = useCallback(() => {
    displayedRelease.current = null;
    setManualFirmware(false);
    setUpdateActionError('');
    setUpdateDismissed(true);
  }, []);

  const acknowledgeUpdate = useCallback(async () => {
    setUpdateActionBusy(true);
    setUpdateActionError('');
    try {
      if (displayedRelease.current) {
        skipUpdateOverlay();
        return;
      }
      const result = await dismissReleaseNotes();
      previousReleaseRef.current = announcementReady(result.update);
      setUpdateStatus(result.update);
      skipUpdateOverlay();
    } catch (error) {
      setUpdateActionError(error instanceof Error ? error.message : 'Unable to save the release announcement dismissal.');
    } finally {
      setUpdateActionBusy(false);
    }
  }, [skipUpdateOverlay]);

  const updateOverlay = !updateDismissed || updateStatus?.active || updateStatus?.firmware?.active ? (
    <UpdateProgressOverlay
      update={updateStatus}
      manualFirmware={manualFirmware}
      actionBusy={updateActionBusy}
      actionError={updateActionError}
      onSkip={skipUpdateOverlay}
      onDone={() => void acknowledgeUpdate()}
      onRetry={() => void retryRaucUpdate()}
      onReboot={() => void rebootIntoUpdate()}
      onFlashFirmware={() => void flashFirmwareFromOverlay()}
    />
  ) : null;
  return { updateStatus, refreshUpdateStatus, startRaucUpdate, startGitSoftUpdate, startFirmwareUpdate, setManualFirmware, setUpdateActionError, setUpdateDismissed, updateOverlay };
}

const usbTransferPrompts = {
  enable: {
    title: 'Enable USB Data Transfer?',
    description: 'Artemis pauses local file access while your computer uses the transfer drive. Eject the drive on your computer when you finish.',
    confirmLabel: 'Enable Transfer',
  },
  disable: {
    title: 'Finish USB Data Transfer?',
    description: 'Confirm that you have safely ejected the Artemis drive from your computer.',
    confirmLabel: 'Drive Ejected',
  },
};
const usbHostWarning = 'A USB host still appears to be connected.';

function UsbTransferDialog({ usbDialog, hostConnected, busy, onCancel, onConfirm }: {
  usbDialog: 'enable' | 'disable'; hostConnected: boolean; busy: boolean; onCancel: () => void; onConfirm: () => void;
}) {
  return <ConfirmationDialog
    {...usbTransferPrompts[usbDialog]}
    icon={<Usb size={30} aria-hidden="true" />}
    busy={busy}
    onCancel={onCancel}
    onConfirm={onConfirm}
  >
    {usbDialog === 'disable' && hostConnected ? <p className="file-dialog-warning">{usbHostWarning}</p> : null}
  </ConfirmationDialog>;
}

function DeviceUpdates({ setStatus }: { setStatus: (message: string, tone?: StatusTone) => void }) {
  const { updateStatus, startRaucUpdate, setUpdateDismissed, updateOverlay } = useDeviceUpdates(setStatus);
  const previousBundle = useRef('');
  const [busy, setBusy] = useState('');
  const [tab, setTab] = useState<UpdateTab | 'recovery'>('wifi');
  const locked = Boolean(busy || updateStatus?.active || updateStatus?.firmware?.active || updateStatus?.rebootRequired);
  useEffect(() => {
    const report = () => window.parent.postMessage({ type: 'artemis-update-state', tab, locked }, '*');
    const receive = (event: MessageEvent) => {
      if (event.source !== window.parent || !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(event.origin)) return;
      if (event.data?.type === 'artemis-update-query') report();
      if (event.data?.type !== 'artemis-update-select' || locked || document.querySelector('dialog[open], [role="dialog"]')) return;
      const next = event.data.tab;
      if (next === 'wifi' || next === 'usb' || next === 'recovery') setTab(next);
    };
    window.addEventListener('message', receive);
    report();
    return () => window.removeEventListener('message', receive);
  }, [tab, locked]);
  return <div className="device-updates">
    {tab === 'recovery' ? <main className="repair-actions"><RecoveryActions busy={locked} /></main> :
      <UpdatesPage key={tab} tab={tab} busy={Boolean(busy)} update={updateStatus} previousUsbBundle={previousBundle}
        onBusyChange={setBusy} onStartUpdate={startRaucUpdate} onShowStatus={() => setUpdateDismissed(false)} />}
    {updateOverlay}
  </div>;
}

function DeviceUsb({ setStatus }: { setStatus: (message: string, tone?: StatusTone) => void }) {
  const { usb, setUsb, refresh, error } = useUsbStatus();
  const [busy, setBusy] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const active = isUsbTransferActive(usb);
  const available = usb?.installed && (active || usb.available);
  async function confirm() {
    if (busy) return;
    setBusy(true);
    try {
      const result = await setUsbTransferEnabled(!active);
      setUsb(result.usb);
      setStatus(result.message || result.usb.message, 'ok');
      setDismissed(true);
    } catch (reason) {
      setStatus(reason instanceof Error ? reason.message : 'Unable to change USB transfer.', 'error');
      setDismissed(true);
      void refresh();
    } finally { setBusy(false); }
  }
  const prompt = usbTransferPrompts[active ? 'disable' : 'enable'];
  return <main className="page device-usb-page">
    {available && !dismissed ? <>
      <h2>{prompt.title}</h2>
      <p>{prompt.description}</p>
      {active && usb?.hostConnected && <p className="file-dialog-warning">{usbHostWarning}</p>}
      <button type="button" className="action-button action-button--primary" disabled={busy} onClick={() => void confirm()}>
        {prompt.confirmLabel}
      </button>
    </> : <>
      <p>{error || usb?.message || 'Checking USB transfer…'}</p>
      {available && <button type="button" className="action-button" onClick={() => setDismissed(false)}>
        {active ? 'Finish USB Transfer' : 'Enable USB Transfer'}
      </button>}
    </>}
  </main>;
}

function DeviceStorage() {
  const [volume, setVolume] = useState<StorageViewId>('user');
  const [report, setReport] = useState<StorageReport | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    void fetchStorageReport(controller.signal).then(result => {
      if (!controller.signal.aborted) setReport(result);
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Unable to read storage.');
    });
    return () => controller.abort();
  }, [attempt]);

  return <main className="device-storage-page">
    <div className="secondary-nav" role="group" aria-label="Storage volume">
      {(['user', 'data'] as const).map(id => <button key={id} type="button" aria-pressed={volume === id}
        className={'secondary-nav-button' + (volume === id ? ' secondary-nav-button--active' : '')}
        onClick={() => setVolume(id)}>{id === 'user' ? 'User Files' : 'Device Data'}</button>)}
    </div>
    {report ? <StorageOverview volume={volume === 'user' ? report.userVolume : report.dataPartition}
      title={volume === 'user' ? 'User Files' : 'Device Data'} />
      : <div className="storage-loading" role="status">{error || 'Reading storage breakdown…'}
        {error && <button type="button" className="action-button" onClick={() => setAttempt(value => value + 1)}>Retry</button>}
      </div>}
  </main>;
}

function useStatusNotice() {
  const [status, setMessage] = useState<StatusState>({ message: '', tone: 'idle' });
  const setStatus = useCallback((message: string, tone: StatusTone = 'idle', source?: StatusState['source']) => {
    setMessage({ message, tone, source });
  }, []);
  useEffect(() => {
    if (!status.message) return;
    const timer = window.setTimeout(() => setStatus(''), 4000);
    return () => window.clearTimeout(timer);
  }, [status, setStatus]);
  return { status, setStatus };
}

function StatusNotice({ status, onDismiss }: { status: StatusState; onDismiss: () => void }) {
  if (!status.message) return null;
  return <div role="status" className={`status-bar status-bar--${status.tone}`}>
    <button type="button" aria-label={`Dismiss notification. ${status.message}`} onClick={onDismiss}>{status.message}</button>
  </div>;
}

function HoustonDevicePage({ page }: { page: 'wifi' | 'usb' | 'updates' }) {
  const { status, setStatus } = useStatusNotice();
  const dropdown = page === 'wifi' && new URLSearchParams(window.location.search).get('layout') === 'dropdown';
  return <div className={`app-shell houston-device-page${dropdown ? ' houston-device-page--dropdown' : ''}`}><div className="content-frame">
    {page === 'wifi' ? <HoustonWifiPage setStatus={setStatus} dropdown={dropdown} /> : page === 'updates' ?
      <DeviceUpdates setStatus={setStatus} /> : <DeviceUsb setStatus={setStatus} />}
  </div><StatusNotice status={status} onDismiss={() => setStatus('')} /></div>;
}

function SetupDevicePage() {
  const { status, setStatus } = useStatusNotice();
  return <div className="setup-device-page">
    <FirstBootSetup wifi={(back, next) => <WifiPage setStatus={setStatus} setup={{ back, next }} />} />
    <StatusNotice status={status} onDismiss={() => setStatus('')} />
  </div>;
}

export function App() {
  const page = new URLSearchParams(window.location.search).get('device');
  if (page === 'setup') return <SetupDevicePage />;
  if (page === 'storage') return <DeviceStorage />;
  return <UsbStatusProvider>{page === 'wifi' || page === 'updates' || page === 'usb'
    ? <HoustonDevicePage page={page} /> : <Launchpad />}</UsbStatusProvider>;
}

function Launchpad() {
  const [conversion, setConversion] = useState(false);
  const titleTaps = useRef<number[]>([]);
  const [libraryTitle, setLibraryTitle] = useState('');
  const [pageBack, setPageBack] = useState<(() => void) | null>(null);
  const registerPageBack = useCallback((handler: (() => void) | null) => setPageBack(() => handler), []);
  const [animationsPaused, setAnimationsPaused] = useState(false);
  const animationTracking = useRef<ReturnType<typeof trackBackgroundAnimations> | null>(null);
  const [terminalSession, setTerminalSession] = useState<{ id: string; packageTitle?: string } | null>(null);
  const { usb, setUsb, refresh: refreshUsb, error: usbError } = useUsbStatus();
  const [usbDialog, setUsbDialog] = useState<'enable' | 'disable' | null>(null);
  const usbRequestPending = useRef(false);
  const usbTransferActive = isUsbTransferActive(usb);
  const closeTerminal = useCallback(() => setTerminalSession(null), []);
  const appActionPendingRef = useRef(false);
  const maintenanceNoticeId = useRef('');
  const crashReportDismissPendingRef = useRef<string | null>(null);
  const houstonLaunchStartedAtRef = useRef(0);
  const powerRequestPendingRef = useRef(false);
  const [catalog, setCatalog] = useState<CatalogPayload | null>(null);
  const [navigation, setNavigation] = useState<{ current: LaunchpadLocation; previous: LaunchpadLocation[] }>({
    current: { page: 'apps', tab: 'wifi' },
    previous: [],
  });
  const previousUsbBundle = useRef('');
  const { page: activePage, tab: updateTab, library: libraryView = false } = navigation.current;
  const browsingLocalStorage = activePage === 'storage' && !usbTransferActive;
  const category = getCategory(activePage);
  const onCategoryPage = activePage === category.id;
  const [categoryChoice, setCategoryChoice] = useState<number | null>(null);
  const [assetVisit, setAssetVisit] = useState(0);
  const [appIndex, setAppIndex] = useState<number | null>(null);
  const [websiteIndex, setWebsiteIndex] = useState(0);
  const [packageIndex, setPackageIndex] = useState(0);
  const packageCatalog = usePackageCatalog(Boolean(terminalSession), activePage === 'packages');
  const [packageToRemove, setPackageToRemove] = useState<PackageEntry | null>(null);
  const { appSlides, availablePackages } = useMemo(() => {
    const nativeApps = catalog?.apps ?? [];
    const installedPackages = packageCatalog.entries.filter(entry => entry.installed);
    const installedPackageKeys = new Set(installedPackages.map(entry => entry.key));
    const installedAppIds = new Set(nativeApps.filter(app => app.installed).map(app => app.appId));
    return {
      appSlides: [
        ...nativeApps.filter(app => !installedPackageKeys.has(app.appId)),
        ...installedPackages,
      ].filter(app => !['calculator'].includes('key' in app ? app.key : app.appId)),
      availablePackages: packageCatalog.entries.filter(entry => !entry.installed && !installedAppIds.has(entry.key)),
    };
  }, [catalog?.apps, packageCatalog.entries]);
  const [footswitchStatus, setFootswitchStatus] = useState<FootswitchStatus | null>(null);
  const [busyLabel, setBusyLabel] = useState('');
  const { status, setStatus } = useStatusNotice();
  const [houstonLoadingStatus, setHoustonLoadingStatus] = useState<HoustonLoadingStatus>(INITIAL_HOUSTON_LOADING_STATUS);
  const [houstonLoadingVisible, setHoustonLoadingVisible] = useState(false);
  const [houstonLaunchResult, setHoustonLaunchResult] = useState<HoustonCardStatus | null>(null);
  const houstonAvailabilityError = usbTransferActive ? 'Disable USB Transfer First' : null;
  const [canConvert, setCanConvert] = useState(false);
  useEffect(() => { void conversionEligible().then(setCanConvert).catch(() => setCanConvert(false)); }, []);
  const [resumeAfterPassword, setResumeAfterPassword] = useState<(() => void) | null>(null);
  const [thirdPartyAction, setThirdPartyAction] = useState<(() => void) | null>(null);
  const [powerDialog, setPowerDialog] = useState<PowerDialogState>(null);
  const [powerStatus, setPowerStatus] = useState<SystemPowerStatus | null>(null);
  const [offlineWebsiteMessage, setOfflineWebsiteMessage] = useState<string | null>(null);
  const [crashReport, setCrashReport] = useState<CrashReport | null>(null);


  useEffect(() => {
    const tracking = trackBackgroundAnimations(setAnimationsPaused);
    animationTracking.current = tracking;
    return () => {
      tracking.stop();
      animationTracking.current = null;
    };
  }, []);



  const loadCatalog = useCallback(async () => {
    try {
      const next = await fetchCatalog();
      setCatalog(next);
      setFootswitchStatus(next.footswitch ?? null);
      setWebsiteIndex((current) => Math.max(0, Math.min(next.websites.length - 1, current)));
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to load Launchpad catalog.', 'error');
    }
  }, [setStatus]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  useEffect(() => {
    if (!houstonLoadingVisible) {
      return;
    }

    let cancelled = false;
    const refresh = async () => {
      try {
        const result = await fetchHoustonLoadingStatus();
        if (cancelled || !result.available) {
          return;
        }
        if (typeof result.updatedAt === 'number' && result.updatedAt < houstonLaunchStartedAtRef.current) {
          return;
        }
        setHoustonLoadingStatus(result);
        if (result.dismissed) {
          setHoustonLoadingVisible(false);
        }
      } catch {
        // The initial screen remains useful if status polling is unavailable.
      }
    };

    void refresh();
    const timer = window.setInterval(() => void refresh(), 150);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [houstonLoadingVisible]);

  const { updateStatus, refreshUpdateStatus, startRaucUpdate, startGitSoftUpdate, startFirmwareUpdate, setManualFirmware, setUpdateActionError, setUpdateDismissed, updateOverlay } = useDeviceUpdates(setStatus);

  const refreshFootswitchStatus = useCallback(async () => {
    try {
      const result = await fetchFootswitchStatus();
      setFootswitchStatus(result.footswitch);
      setCatalog((current) => current ? { ...current, footswitch: result.footswitch } : current);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to load footswitch status.', 'error');
    }
  }, [setStatus]);

  useEffect(() => {
    if (activePage === 'power') {
      void refreshFootswitchStatus();
    }
  }, [activePage, refreshFootswitchStatus]);

  useEffect(() => {
    if (usb && !usbTransferActive) {
      setHoustonLaunchResult(current => current?.message === 'Disable USB Transfer First' ? null : current);
    }
  }, [usb, usbTransferActive]);

  const followHandoff = useCallback(async <T extends { page?: 'system' },>(result: T) => {
    if (result.page === 'system') {
      await initialiseLanguage();
      setNavigation({ current: { page: 'power', tab: 'wifi' }, previous: [{ page: 'apps', tab: 'wifi' }] });
    }
    return result;
  }, []);

  useEffect(() => {
    if (!catalog?.instanceId) {
      return;
    }
    // The loading shell is not a usable recovery UI. Report only after the
    // catalog-backed controls render, including in React StrictMode.
    return startUiReadinessReporting(() => reportUiReady(catalog.instanceId).then(followHandoff));
  }, [catalog?.instanceId, followHandoff]);

  useEffect(() => {
    if (!catalog?.instanceId) {
      return;
    }
    const heartbeat = () => {
      void reportRuntimeHeartbeat('launchpad', catalog.instanceId).then(followHandoff).catch(() => {
        // The process supervisor owns recovery if Launchpad stops answering.
      });
    };
    const initial = window.setTimeout(heartbeat, 2000);
    const timer = window.setInterval(heartbeat, 2000);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(timer);
    };
  }, [catalog?.instanceId, followHandoff]);

  useEffect(() => {
    let cancelled = false;
    const refresh = async () => {
      try {
        const result = await fetchRecoveryStatus();
        if (!cancelled && result.maintenance && result.maintenance.id !== maintenanceNoticeId.current) {
          maintenanceNoticeId.current = result.maintenance.id;
          setStatus(result.maintenance.message, result.maintenance.failed ? 'error' : 'ok');
        }
        if (!cancelled) animationTracking.current?.updateRuntime(result);
        if (
          !cancelled
          && (!result.report || result.report.id !== crashReportDismissPendingRef.current)
        ) {
          setCrashReport(result.report);
        }
      } catch {
        // A restarted server or browser will retry when it becomes available.
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  const runAppAction = useCallback(async (appId: string, action: 'launch' | 'install' | 'update' | 'uninstall', confirmed = false) => {
    if (appActionPendingRef.current) {
      return;
    }
    if (!confirmed && (action === 'install' && !['houston', 'calculator', 'terminal'].includes(appId))) {
      setThirdPartyAction(() => () => void runAppAction(appId, action, true));
      return;
    }
    const isHoustonLaunch = appId === 'houston' && action === 'launch';
    const statusSource = isHoustonLaunch ? 'houston' : undefined;
    appActionPendingRef.current = true;
    if (isHoustonLaunch) {
      const update = updateStatus ?? await refreshUpdateStatus();
      if (update?.firmware?.required || update?.firmware?.active || update?.active) {
        setUpdateActionError('');
        setUpdateDismissed(false);
        appActionPendingRef.current = false;
        return;
      }
      houstonLaunchStartedAtRef.current = Date.now() / 1000;
      setHoustonLoadingStatus(INITIAL_HOUSTON_LOADING_STATUS);
      setHoustonLoadingVisible(true);
      setHoustonLaunchResult(null);
    }
    setBusyLabel(`${appId}:${action}`);
    setStatus(`${action[0].toUpperCase()}${action.slice(1)} requested...`, 'idle', statusSource);
    try {
      if (appId === 'terminal' && action === 'launch') {
        const result = await terminalRequest<{ sessionId: string }>('start', { cols: 80, rows: 24 });
        setTerminalSession({ id: result.sessionId });
        return;
      }
      if (isHoustonLaunch) {
        // A physical footswitch launch starts the UART handoff immediately. Give
        // React and Chromium a full paint first so startup feedback is visible.
        await waitForUiPaint();
      }
      const result = await appAction(appId, action);
      setStatus(result.message || 'Action complete.', result.ok ? 'ok' : 'error', statusSource);
      if (isHoustonLaunch) {
        setHoustonLaunchResult(result.ok
          ? { tone: 'ready', message: 'Houston Started' }
          : { tone: 'error', message: friendlyHoustonErrorMessage(result.message) });
        if (!result.ok) setHoustonLoadingVisible(false);
      }
      if (result.catalog) {
        setCatalog(result.catalog);
      } else {
        await loadCatalog();
      }
    } catch (error) {
      if (error instanceof DevicePasswordRequired) {
        setStatus('');
        setResumeAfterPassword(() => () => void runAppAction(appId, action, true));
        return;
      }
      const errorMessage = error instanceof Error ? error.message : 'Action failed.';
      setStatus(errorMessage, 'error', statusSource);
      if (isHoustonLaunch) {
        setHoustonLaunchResult({ tone: 'error', message: friendlyHoustonErrorMessage(errorMessage) });
        setHoustonLoadingVisible(false);
      }
    } finally {
      appActionPendingRef.current = false;
      setBusyLabel('');
    }
  }, [loadCatalog, refreshUpdateStatus, setStatus, updateStatus]);

  const handleWebsiteOpen = useCallback(async (websiteId: string) => {
    setBusyLabel(`website:${websiteId}`);
    setStatus('Preparing website viewer and audio route...');
    try {
      const result = await openWebsite(websiteId);
      setStatus(result.message || 'Opening website...', result.ok ? 'ok' : 'error');
      window.setTimeout(() => {
        window.location.assign(result.url);
      }, 180);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to open website.';
      if (error instanceof ApiRequestError && error.payload.offline === true) {
        setOfflineWebsiteMessage(message);
      }
      setStatus(message, 'error');
      setBusyLabel('');
    }
  }, [setStatus]);

  const handleRefreshIpAddress = useCallback(async () => {
    setBusyLabel('wifi:ip');
    setStatus('Refreshing Wi-Fi IP address...');
    try {
      const result = await refreshWifiIpAddress();
      setCatalog((current) => current ? { ...current, ipAddress: result.ipAddress } : current);
      setStatus(result.message || 'Wi-Fi IP address refreshed.', result.ok ? 'ok' : 'error');
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to refresh Wi-Fi IP address.', 'error');
    } finally {
      setBusyLabel('');
    }
  }, [setStatus]);


  const handleToggleFootswitchUart = useCallback(async () => {
    const nextEnabled = !(footswitchStatus?.enabled ?? false);
    setBusyLabel('footswitch:uart');
    setStatus(nextEnabled ? 'Enabling footswitch UART...' : 'Disabling footswitch UART...');
    try {
      const result = await setFootswitchUartEnabled(nextEnabled);
      setFootswitchStatus(result.footswitch);
      setCatalog((current) => current ? { ...current, footswitch: result.footswitch } : current);
      setStatus(result.message || (nextEnabled ? 'Footswitch UART enabled.' : 'Footswitch UART disabled.'), result.ok ? 'ok' : 'error');
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to update footswitch UART.', 'error');
    } finally {
      setBusyLabel('');
    }
  }, [footswitchStatus?.enabled, setStatus]);

  const handlePowerConfirm = useCallback(async (action: SystemPowerAction) => {
    if (powerRequestPendingRef.current) {
      return;
    }

    const message = action === 'shutdown'
      ? 'Shutting down Artemis…'
      : action === 'restart-kiosk'
        ? 'Restarting Launchpad…'
        : 'Restarting Artemis…';
    powerRequestPendingRef.current = true;
    setPowerDialog(null);
    setPowerStatus({ ok: true, action, state: 'running', message, isRunning: true });
    setBusyLabel(`system:${action}`);
    setStatus(message);
    try {
      const result = await requestSystemPower(action);
      setPowerStatus(result);
      if (!result.isRunning) {
        powerRequestPendingRef.current = false;
        setBusyLabel('');
        const fallback = action === 'shutdown'
          ? 'Unable to shut down Artemis.'
          : action === 'restart-kiosk'
            ? 'Unable to restart Launchpad.'
            : 'Unable to restart Artemis.';
        setStatus(result.message || fallback, 'error');
      }
    } catch (error) {
      powerRequestPendingRef.current = false;
      setPowerStatus(null);
      setBusyLabel('');
      const fallback = action === 'shutdown'
        ? 'Unable to shut down Artemis.'
        : action === 'restart-kiosk'
          ? 'Unable to restart Launchpad.'
          : 'Unable to restart Artemis.';
      setStatus(error instanceof Error ? error.message : fallback, 'error');
    }
  }, [setStatus]);

  useEffect(() => {
    if (!powerStatus?.isRunning) {
      return undefined;
    }

    let cancelled = false;
    const refresh = async () => {
      try {
        const result = await fetchSystemPowerStatus();
        if (cancelled) {
          return;
        }
        setPowerStatus(result);
        if (!result.isRunning) {
          powerRequestPendingRef.current = false;
          setBusyLabel('');
          if (result.state === 'error') {
            setStatus(result.message || 'The system power request failed.', 'error');
          } else if (powerStatus.action === 'restart-kiosk') {
            // Chromium can survive a Launchpad process recycle. Refresh the
            // startup snapshot when polling reaches the replacement server.
            await loadCatalog();
          }
        }
      } catch {
        // Losing the local server is expected while the operating system exits.
      }
    };

    const timer = window.setInterval(() => void refresh(), 500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [loadCatalog, powerStatus?.action, powerStatus?.isRunning, setStatus]);

  const systemPowerDisabled = Boolean(busyLabel || powerStatus?.isRunning || updateStatus?.active || updateStatus?.firmware?.active);
  const packageBusy = systemPowerDisabled || usbTransferActive || packageCatalog.loading;
  const appCount = appSlides.length;
  const houstonIndex = appSlides.findIndex(app => 'appId' in app && app.appId === 'houston');
  const activeAppIndex = Math.max(0, Math.min(appCount - 1, appIndex ?? houstonIndex));
  const packageCount = availablePackages.length;
  const activePackageIndex = Math.max(0, Math.min(packageCount - 1, packageIndex));

  const startPackage = useCallback(async (entry: PackageEntry, action: PackageAction, confirmed = false) => {
    if (appActionPendingRef.current) return;
    if (!confirmed && action === 'install' && !['houston', 'calculator', 'terminal'].includes(entry.key)) {
      setThirdPartyAction(() => () => void startPackage(entry, action, true));
      return;
    }
    appActionPendingRef.current = true;
    setBusyLabel('package:' + action);
    setStatus('');
    try {
      const result = await terminalRequest<{ sessionId: string }>('start', { key: entry.key, action, cols: 80, rows: 24 }, undefined, 'package-session');
      setTerminalSession({ id: result.sessionId, packageTitle: entry.title });
    } catch (error) {
      if (error instanceof DevicePasswordRequired) {
        setResumeAfterPassword(() => () => void startPackage(entry, action, true));
        return;
      }
      setStatus(error instanceof Error ? error.message : 'Unable to start AppMan.', 'error');
    } finally {
      appActionPendingRef.current = false;
      setBusyLabel('');
    }
  }, [setStatus]);

  const selectActiveCarouselItem = useCallback(() => {
    if (!catalog || busyLabel) {
      return;
    }

    const connection = document.querySelector<HTMLButtonElement>('.carousel-cell[data-active="true"] [data-connection-action]');
    if (connection) { connection.click(); return; }

    if (activePage === 'apps') {
      const app = appSlides[activeAppIndex];
      if (app && 'key' in app) {
        const action = getPackagePrimaryAction(app);
        if (action && !packageBusy) void startPackage(app, action);
      } else if (app) {
        void runAppAction(app.appId, app.installed ? 'launch' : 'install');
      }
      return;
    }

    if (activePage === 'websites') {
      const websites = catalog.websites.filter(website => website.websiteId !== 'tone-3000');
      const safeIndex = Math.max(0, Math.min(websites.length - 1, websiteIndex));
      const website = websites[safeIndex];
      if (website) {
        void handleWebsiteOpen(website.websiteId);
      }
      return;
    }

    if (activePage === 'packages' && !packageBusy) {
      const entry = availablePackages[activePackageIndex];
      const action = entry && getPackagePrimaryAction(entry);
      if (action) void startPackage(entry, action);
    }
  }, [activeAppIndex, activePage, activePackageIndex, appSlides, availablePackages, busyLabel, catalog, handleWebsiteOpen, packageBusy, runAppAction, startPackage, websiteIndex]);

  const resetPageContext = useCallback(() => {
    setCategoryChoice(null);
    setStatus('');
  }, [setStatus]);

  const selectPage = useCallback((page: PageId, tab: UpdateTab = 'wifi', library = false) => {
    resetPageContext();
    if (page === 'nam' || page === 'ir') setAssetVisit(visit => visit + 1);
    setNavigation(current => current.current.page === page && current.current.tab === tab && Boolean(current.current.library) === library
      ? current
      : { current: { page, tab, library }, previous: [...current.previous, current.current] });
  }, [resetPageContext]);

  const selectLibrary = useCallback((page: LibraryPage) => {
    selectPage(page, 'wifi', page === 'storage');
  }, [selectPage]);

  const goBack = useCallback(() => {
    resetPageContext();
    setNavigation(current => {
      const previous = current.previous[current.previous.length - 1];
      return previous ? { current: previous, previous: current.previous.slice(0, -1) } : current;
    });
  }, [resetPageContext]);

  const goHome = () => {
    setAppIndex(null);
    selectPage('apps');
  };

  const websiteCount = catalog?.websites.filter(website => website.websiteId !== 'tone-3000').length ?? 0;
  const carouselPages = useMemo(() => CAROUSEL_PAGES.filter(page =>
    page === activePage || (page !== 'apps' || appCount > 0) && (page !== 'websites' || websiteCount > 0)
  ), [activePage, appCount, websiteCount]);
  const carouselPageIndex = carouselPages.indexOf(activePage);
  const slideCount = activePage === 'apps' ? appCount : activePage === 'websites' ? websiteCount : activePage === 'packages' ? packageCount : 0;
  const slideIndex = activePage === 'packages' ? activePackageIndex
    : activePage === 'apps' ? activeAppIndex : Math.max(0, Math.min(slideCount - 1, websiteIndex));
  const carouselBusy = Boolean(busyLabel) || (activePage === 'packages' && packageCatalog.loading);
  const canGoToPreviousSlide = carouselPageIndex > 0 || slideCount > 0 && slideIndex > 0;
  const canGoToNextSlide = carouselPageIndex < carouselPages.length - 1 || slideIndex < slideCount - 1;
  const showCarouselNavigation = Boolean(catalog) && carouselPageIndex >= 0;

  const moveActiveCarousel = useCallback((offset: -1 | 1) => {
    if (carouselBusy || carouselPageIndex < 0) return;
    const nextSlide = slideIndex + offset;
    if (nextSlide >= 0 && nextSlide < slideCount) {
      if (activePage === 'apps') setAppIndex(nextSlide);
      else if (activePage === 'websites') setWebsiteIndex(nextSlide);
      else setPackageIndex(nextSlide);
      return;
    }
    const nextPage = carouselPages[carouselPageIndex + offset];
    if (!nextPage) return;
    if (nextPage === 'apps') setAppIndex(offset < 0 ? appCount - 1 : 0);
    if (nextPage === 'websites') setWebsiteIndex(offset < 0 ? websiteCount - 1 : 0);
    if (nextPage === 'packages') setPackageIndex(offset < 0 ? Infinity : 0);
    selectPage(nextPage);
  }, [activePage, appCount, carouselBusy, carouselPageIndex, carouselPages, selectPage, slideCount, slideIndex, websiteCount]);

  const executeFootswitchTap = useCallback((switchId: number) => {
    if (busyLabel || document.querySelector('[aria-modal="true"]')) return;
    if (switchId === 1 || switchId === 2) {
      const offset = switchId === 1 ? -1 : 1;
      const setupArrow = document.querySelector<HTMLButtonElement>(
        `.carousel-cell[data-active="true"] .slide-setup .choice-stepper button:${offset < 0 ? 'first' : 'last'}-child:not(:disabled)`,
      );
      if (setupArrow) {
        setupArrow.click();
        return;
      }
      if (!scrollActiveContent(offset)) selectPage(pageOffset(activePage, offset));
      return;
    }
    if (onCategoryPage) {
      if (switchId === 4) {
        selectPage(categoryDestination(category.pages[categoryChoice ?? 0]));
      } else {
        const count = category.pages.length;
        const offset = switchId === 3 ? -1 : 1;
        setCategoryChoice(current => ((current ?? 0) + offset + count) % count);
      }
      return;
    }
    if (switchId === 3) {
      moveActiveCarousel(-1);
      return;
    }
    if (switchId === 4) {
      selectActiveCarouselItem();
      return;
    }
    if (switchId === 5) {
      moveActiveCarousel(1);
    }
  }, [activePage, busyLabel, category, categoryChoice, moveActiveCarousel, onCategoryPage, selectActiveCarouselItem, selectPage]);

  useEffect(() => {
    const keyToSwitchId = new Map<string, number>();
    FOOTSWITCH_KEYS.forEach((key, index) => {
      keyToSwitchId.set(key, index + 1);
    });

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) {
        return;
      }
      if (isTextInputTarget(event.target)) {
        return;
      }

      const switchId = keyToSwitchId.get(normaliseKey(event.key));
      if (!switchId) {
        return;
      }

      event.preventDefault();
      executeFootswitchTap(switchId);
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [executeFootswitchTap]);

  useEffect(() => {
    const handleFootswitchEvent = (event: FootswitchRuntimeEvent) => {
      if (!event.pressed) {
        return;
      }

      const switchId = Number(event.switchId ?? event.switch);
      if (!Number.isInteger(switchId) || switchId < 1 || switchId > 5) {
        return;
      }

      if (routeReleaseNotesFootswitch(switchId, true)) return;

      const key = FOOTSWITCH_KEYS[switchId - 1];
      if (key) {
        dispatchSyntheticFootswitchKey(key);
      }
    };

    return subscribeFootswitchEvents(handleFootswitchEvent);
  }, []);


  const confirmUsb = async () => {
    if (!usbDialog || systemPowerDisabled || usbRequestPending.current) return;
    const enabling = usbDialog === 'enable';
    usbRequestPending.current = true;
    setUsbDialog(null);
    setBusyLabel('usb-transfer');
    setStatus(enabling ? 'Preparing USB data transfer…' : 'Returning storage to Artemis…');
    try {
      const result = await setUsbTransferEnabled(enabling);
      setUsb(result.usb);
      setStatus(result.message || 'USB transfer state updated.', result.ok ? 'ok' : 'error');
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Unable to change USB transfer mode.', 'error');
      void refreshUsb();
    } finally {
      usbRequestPending.current = false;
      setBusyLabel('');
    }
  };

  const content = useMemo(() => {
    if (!catalog) {
      return (
        <main className="page page--centered">
          <h1>Launchpad</h1>
          <p className="loading-copy">Loading catalog...</p>
        </main>
      );
    }

    if (onCategoryPage) {
      return <CategoryPage category={category} selected={categoryChoice} busy={Boolean(busyLabel)} onPage={selectPage} />;
    }

    if (activePage === 'apps') {
      const houstonApp = catalog.apps.find((app) => app.appId === 'houston');
      const updateBlocksHouston = Boolean(updateStatus?.active || updateStatus?.firmware?.active);
      const houstonStatus: HoustonCardStatus = !houstonApp?.installed
        ? { tone: 'error', message: 'Houston Is Not Installed' }
        : houstonLoadingVisible
          ? { tone: 'loading', message: friendlyHoustonLoadingMessage(houstonLoadingStatus) }
          : updateBlocksHouston
            ? { tone: 'error', message: 'Finish the Update First' }
            : updateStatus?.firmware?.required
              ? { tone: 'error', message: 'Firmware Update Required' }
              : houstonAvailabilityError
                ? { tone: 'error', message: houstonAvailabilityError }
                : houstonLaunchResult ?? { tone: 'ready', message: 'Ready to Launch' };
      return (
        <AppsPage
          apps={appSlides}
          activeIndex={activeAppIndex}
          onMove={moveActiveCarousel}
          busy={Boolean(busyLabel) || updateBlocksHouston}
          houstonUnavailable={Boolean(houstonAvailabilityError) && !updateStatus?.firmware?.required}
          houstonStatus={houstonStatus}
          onAction={(appId, action) => void runAppAction(appId, action)}
          packageBusy={packageBusy}
          onPackageAction={startPackage}
          onPackageRemove={setPackageToRemove}
        />
      );
    }

    if (activePage === 'tone3000') {
      return (
        <Tone3000Page
          websiteDisabled={Boolean(busyLabel) || !catalog.websites.some(website => website.websiteId === 'tone-3000')}
          onOpenWebsite={() => void handleWebsiteOpen('tone-3000')}
        />
      );
    }

    if (activePage === 'websites') {
      return (
        <WebsitesPage
          websites={catalog.websites.filter(website => website.websiteId !== 'tone-3000')}
          activeIndex={websiteIndex}
          onMove={moveActiveCarousel}
          busy={Boolean(busyLabel)}
          onOpen={(websiteId) => void handleWebsiteOpen(websiteId)}
        />
      );
    }

    if (activePage === 'packages') {
      return <PackagesPage
        entries={availablePackages}
        error={packageCatalog.error}
        loading={packageCatalog.loading}
        activeIndex={activePackageIndex}
        busy={packageBusy}
        onMove={moveActiveCarousel}
        onAction={startPackage}
        onRemove={setPackageToRemove}
      />;
    }

    if (activePage === 'storage') {
      if (usbTransferActive) {
        return <main className="storage-transfer-message">
          <h1>Local Storage Is Not Available While USB Transfer Is Enabled</h1>
        </main>;
      }
      return (
        <FilesPage
          key="storage"
          updatesOnly={false}
          storageOnly
          showingArchiveLibrary={libraryView}
          onOpenArchiveLibrary={() => selectLibrary('storage')}
          busy={Boolean(busyLabel)}
          updateActive={Boolean(updateStatus?.active || updateStatus?.firmware?.active)}
          update={updateStatus}
          setStatus={setStatus}
          onBusyChange={setBusyLabel}
          onStartUpdate={startRaucUpdate}
          onStartSoftUpdate={startGitSoftUpdate}
          onStartFirmware={async () => {
            const result = await startFirmwareUpdate();
            setUpdateDismissed(false);
            return result;
          }}
        />
      );
    }

    if (activePage === 'nam' || activePage === 'ir' || activePage === 'recordings' || activePage === 'nam-import' || activePage === 'ir-import' || activePage === 'recordings-import' || activePage === 'tracks-import') {
      const mediaProps = {
        busy: Boolean(busyLabel),
        updateActive: Boolean(updateStatus?.active || updateStatus?.firmware?.active),
        onBusyChange: setBusyLabel,
        onOpenHouston: () => void runAppAction('houston', 'launch'),
        onOpenToneWebsite: () => void handleWebsiteOpen('tone-3000'),
        toneWebsiteDisabled: Boolean(busyLabel) || !catalog.websites.some(website => website.websiteId === 'tone-3000'),
      };
      if (activePage === 'recordings-import') {
        return <ImportWizard key={activePage} {...mediaProps} kind="recordings" onClose={goBack} closeLabel="Back to Files" />;
      }
      if (activePage === 'nam-import' || activePage === 'ir-import' || activePage === 'tracks-import') {
        return <ImportWizard key={activePage} {...mediaProps} kind={activePage === 'nam-import' ? 'nam' : activePage === 'ir-import' ? 'ir' : 'tracks'} />;
      }
      return activePage === 'recordings'
        ? <RecordingsPage {...mediaProps} />
        : <AssetPage key={`${activePage}:${assetVisit}`} {...mediaProps} kind={activePage} />;
    }

    if (activePage === 'updates') {
      return <UpdatesPage
        key={updateTab}
        busy={Boolean(busyLabel)}
        update={updateStatus}
        onBusyChange={setBusyLabel}
        onStartUpdate={startRaucUpdate}
        tab={updateTab}
        previousUsbBundle={previousUsbBundle}
        onShowStatus={() => setUpdateDismissed(false)}
      />;
    }


    if (activePage === 'wifi') {
      return <WifiPage setStatus={setStatus} />;
    }

    return (
      <PowerPage
        onCalibrationSaved={() => setStatus("LED calibration saved as the system default.", "ok")}
        version={catalog.version}
        osVersion={catalog.osVersion}
        buildHash={catalog.buildHash}
        ipAddress={catalog.ipAddress}
        footswitch={footswitchStatus ?? catalog.footswitch ?? null}
        firmwareAvailable={Boolean(updateStatus?.firmware?.available)}
        busy={Boolean(busyLabel) || Boolean(powerStatus?.isRunning) || Boolean(updateStatus?.active || updateStatus?.firmware?.active)}
        onRefreshIp={() => void handleRefreshIpAddress()}
        onToggleFootswitch={() => void handleToggleFootswitchUart()}
        onReflashFirmware={() => {
          setManualFirmware(true);
          setUpdateActionError('');
          setUpdateDismissed(false);
        }}
      />
    );
  }, [activeAppIndex, activePage, activePackageIndex, appSlides, assetVisit, availablePackages, busyLabel, catalog, category, categoryChoice, footswitchStatus, goBack, handleRefreshIpAddress, handleToggleFootswitchUart, handleWebsiteOpen, houstonAvailabilityError, houstonLaunchResult, houstonLoadingStatus, houstonLoadingVisible, libraryView, moveActiveCarousel, onCategoryPage, packageBusy, packageCatalog, powerStatus?.isRunning, runAppAction, selectLibrary, selectPage, setStatus, startFirmwareUpdate, startGitSoftUpdate, startPackage, startRaucUpdate, systemPowerDisabled, updateStatus, updateTab, usbTransferActive, websiteIndex]);

  const houstonInstalled = catalog?.apps.some(app => app.appId === 'houston' && app.installed);
  const showFooterStatus = activePage !== 'apps' || (status.message && status.source !== 'houston');
  if (conversion) return <ConversionWizard onClose={() => setConversion(false)}/>;
  if (terminalSession) {
    return <TerminalApp sessionId={terminalSession.id} onExit={closeTerminal} packageTitle={terminalSession.packageTitle} />;
  }

  return (
    <PageBackContext.Provider value={registerPageBack}><FileLibraryTitleContext.Provider value={setLibraryTitle}><FileLibraryNavigationContext.Provider value={busyLabel ? null : selectLibrary}><div className={animationsPaused ? 'app-shell app-shell--background' : 'app-shell'} onPointerDownCapture={animateNavigationIcon}>
      <LaunchpadNavigation
        page={activePage}
        homeCurrent={activePage === 'apps' && (appIndex === null || activeAppIndex === houstonIndex)}
        libraryTitle={libraryTitle}
        busy={Boolean(busyLabel)}
        canGoBack={Boolean(pageBack) || navigation.previous.length > 0}
        onBack={pageBack || goBack}
        onHome={goHome}
        onPage={selectPage}
        onTitle={() => {
          if (!canConvert) return;
          const next = titleTapSequence(titleTaps.current, performance.now());
          titleTaps.current = next.taps;
          if (next.unlock) setConversion(true);
        }}
        onNetworkTitle={() => selectPage('wifi')}
        usbActive={usbTransferActive}
        usbDisabled={browsingLocalStorage || systemPowerDisabled || !usb?.installed || (!usbTransferActive && !usb.available)}
        usbTitle={browsingLocalStorage ? 'Leave Storage to enable USB transfer.' : usbTransferActive ? 'Finish USB Transfer' : usb?.available ? 'Enable USB Transfer' : usb?.message || usbError || 'Checking USB Transfer'}
        onUsb={() => setUsbDialog(usbTransferActive ? 'disable' : 'enable')}
        houstonDisabled={systemPowerDisabled || !houstonInstalled || usbTransferActive}
        houstonTitle={houstonAvailabilityError || (houstonInstalled ? 'Open Houston' : 'Houston Is Not Installed')}
        onHouston={() => void runAppAction('houston', 'launch')}
        onWifi={() => selectPage('wifi')}
        onUpdate={() => selectPage('updates', 'wifi')}
        update={updateStatus}
        updateCurrent={activePage === 'updates' && updateTab === 'wifi'}
        powerDisabled={systemPowerDisabled}
        onPower={() => setPowerDialog('options')}
      />
      <div className={showCarouselNavigation ? 'content-frame content-frame--carousel' : 'content-frame'}>
        {content}
        {showCarouselNavigation && <CarouselNavigation previous={canGoToPreviousSlide} next={canGoToNextSlide}
          busy={carouselBusy} onMove={moveActiveCarousel} />}
      </div>
      {packageToRemove && <PackageRemovalDialog
        entry={packageToRemove}
        busy={packageBusy}
        onCancel={() => setPackageToRemove(null)}
        onConfirm={() => {
          void startPackage(packageToRemove, 'remove');
          setPackageToRemove(null);
        }}
      />}
      {showFooterStatus ? (
        <>
          <StatusNotice status={status} onDismiss={() => setStatus('')} />
          <div className={busyLabel ? 'bottom-progress bottom-progress--active' : 'bottom-progress'} />
        </>
      ) : null}
      {resumeAfterPassword && <DevicePasswordSetup onCancel={() => setResumeAfterPassword(null)} onSaved={() => {
        setResumeAfterPassword(null);
        resumeAfterPassword();
      }} />}
      {thirdPartyAction ? <div className="file-dialog-backdrop"><section className="file-dialog confirmation-dialog" role="alertdialog" aria-modal="true" aria-labelledby="third-party-title" aria-describedby="third-party-description" tabIndex={-1} ref={element => { if (element && !element.contains(document.activeElement)) element.focus({ preventScroll: true }); }} onKeyDown={event => {
        if (event.key === 'Escape') setThirdPartyAction(null);
        if (event.key === 'Tab') {
          const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'));
          const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
          if (buttons.length) { event.preventDefault(); buttons[index < 0 ? (event.shiftKey ? buttons.length - 1 : 0) : (index + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length].focus(); }
        }
      }}>
        <h2 id="third-party-title">This Is a Third Party Application</h2>
        <p id="third-party-description">Trinity Labs does not garentee the performance of this application</p>
        <div className="file-dialog-actions">
          <button className="action-button" onClick={() => setThirdPartyAction(null)}>Cancel</button>
          <button className="action-button action-button--primary" onClick={() => { setThirdPartyAction(null); thirdPartyAction(); }}>Proceed Anyway</button>
        </div>
      </section></div> : null}
      {usbDialog ? (
        <UsbTransferDialog usbDialog={usbDialog} hostConnected={Boolean(usb?.hostConnected)} busy={systemPowerDisabled}
          onCancel={() => setUsbDialog(null)} onConfirm={() => void confirmUsb()} />
      ) : null}
      {powerDialog === 'options' ? (
        !systemPowerDisabled && <PowerOptions onChoose={setPowerDialog} onClose={() => setPowerDialog(null)} />
      ) : powerDialog ? (
        <PowerDialog
          dialog={powerDialog}
          busy={systemPowerDisabled}
          onCancel={() => setPowerDialog(null)}
          onConfirm={(action) => void handlePowerConfirm(action)}
        />
      ) : null}
      {offlineWebsiteMessage ? (
        <OfflineWebsiteDialog
          message={offlineWebsiteMessage}
          onCancel={() => setOfflineWebsiteMessage(null)}
          onOpenWifi={() => {
            setOfflineWebsiteMessage(null);
            selectPage('wifi');
            setStatus('Choose a Wi-Fi network to connect Artemis.');
          }}
        />
      ) : null}
      {powerStatus?.isRunning ? <PowerProgressOverlay status={powerStatus} /> : null}
      {updateOverlay}
      {crashReport ? (
        <CrashReporterDialog
          key={`${crashReport.id}-${!!crashReport.earlierSession}`}
          report={crashReport}
          onDismiss={() => {
            const reportId = crashReport.id;
            crashReportDismissPendingRef.current = reportId;
            setCrashReport(null);
            void dismissCrashReport(reportId)
              .catch(() => {
                // If persistence is briefly unavailable the next poll restores it.
              })
              .finally(() => {
                crashReportDismissPendingRef.current = null;
              });
          }}
        />
      ) : null}
    </div></FileLibraryNavigationContext.Provider></FileLibraryTitleContext.Provider></PageBackContext.Provider>
  );
}
