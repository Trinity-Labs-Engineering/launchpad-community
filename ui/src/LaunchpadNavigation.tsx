import { useEffect, useState } from 'react';
import { ArrowLeft, CircleAlert, CirclePlus, LoaderCircle, Download, Folder, Globe2, HardDrive, House, LayoutGrid, Music, Package, Power, Settings, Usb, Wifi, WifiOff } from 'lucide-react';
import { fetchOnlineUpdate, fetchWifiStatus } from './api';
import toneLabLogo from './assets/TL_LOGO.png';
import { StorageSummary } from './StorageSummary';
import { IrIcon, NamIcon } from './HoustonImportIcons';
import type { OnlineUpdateStatus, UpdateStatus, WifiStatus } from './types';

const GROUPS = [
  {
    id: 'applications', label: 'Apps', icon: LayoutGrid, pages: [
      { id: 'apps', label: 'Apps', icon: LayoutGrid, tone: 'red', description: 'Open Houston and other Artemis apps.' },
      { id: 'websites', label: 'Websites', icon: Globe2, tone: 'green', description: 'Open websites in the Artemis browser.' },
      { id: 'packages', label: 'Packages', icon: Package, tone: 'blue', description: 'Install optional packages.' },
    ]
  },
  {
    id: 'files', label: 'Files', icon: Folder, pages: [
      { id: 'storage', label: 'Storage', icon: HardDrive, tone: 'yellow', description: '' },
      { id: 'nam', label: 'NAM', icon: NamIcon, tone: 'red', importPage: 'nam-import' },
      { id: 'ir', label: 'IR', icon: IrIcon, tone: 'green', importPage: 'ir-import' },
      { id: 'recordings', label: 'Tracks', icon: Music, tone: 'blue', importPage: 'recordings-import' },
    ]
  },
  {
    id: 'system', label: 'System', icon: Settings, pages: [
      { id: 'updates', label: 'Updates', icon: Download, tone: 'red', description: 'Update over Wi-Fi.' },
      { id: 'wifi', label: 'Wi-Fi', icon: Wifi, tone: 'green', description: 'Connect to Wi-Fi.' },
      { id: 'power', label: 'System', icon: Settings, tone: 'blue', description: 'Manage settings.' },
    ]
  },
] as const;

type Category = typeof GROUPS[number];
type Destination = Category['pages'][number];
export type AssetImportPageId = Extract<Destination, { importPage: string }>['importPage'] | 'tracks-import';
export type PageId = Category['id'] | Destination['id'] | AssetImportPageId | 'tone3000';
const PAGE_ALIASES = { 'nam-import': 'nam', 'ir-import': 'ir', 'recordings-import': 'recordings', 'tracks-import': 'recordings', tone3000: 'apps' } as const;
const PAGE_TITLES = { 'nam-import': 'Import NAM', 'ir-import': 'Import IR', 'recordings-import': 'Import Tracks', 'tracks-import': 'Import Tracks', tone3000: 'TONE3000' } as const;

function isPageAlias(page: PageId): page is keyof typeof PAGE_ALIASES {
  return Object.prototype.hasOwnProperty.call(PAGE_ALIASES, page);
}
const PAGES: readonly Destination[] = GROUPS.flatMap<Destination>(group => group.pages);

export function getCategory(page: PageId): Category {
  const destination = isPageAlias(page) ? PAGE_ALIASES[page] : page;
  return GROUPS.find(group => group.id === destination || group.pages.some(item => item.id === destination)) ?? GROUPS[0];
}

export function pageOffset(page: PageId, offset: -1 | 1): PageId {
  const category = getCategory(page);
  if (page === category.id) {
    return GROUPS[(GROUPS.indexOf(category) + offset + GROUPS.length) % GROUPS.length].id;
  }
  const index = PAGES.findIndex(item => item.id === (isPageAlias(page) ? PAGE_ALIASES[page] : page));
  return PAGES[(index + offset + PAGES.length) % PAGES.length].id;
}

export function categoryDestination(destination: Destination): PageId {
  return 'importPage' in destination ? destination.importPage : destination.id;
}

export function CategoryPage({ category, selected, busy, onPage }: {
  category: Category;
  selected: number | null;
  busy: boolean;
  onPage: (page: PageId, method?: 'usb' | 'wifi') => void;
}) {
  return (
    <main className="category-page" aria-label={category.label}>
      <nav className={`category-choices category-choices--${category.id}`} aria-label={`${category.label} pages`}>
        {category.pages.map((destination, index) => {
          const { id, label, icon: Icon, tone } = destination;
          const isSelected = selected === index;
          const scrollIntoView = isSelected ? (tile: HTMLElement | null) => tile?.scrollIntoView({ block: 'nearest' }) : undefined;
          if (id === 'updates') return (
            <div key={id} className="category-choice category-choice--updates" data-tone={tone}
              data-selected={isSelected || undefined} data-disabled={busy || undefined} ref={scrollIntoView}>
              <button type="button" className="category-update-primary" aria-label={label} aria-describedby="choice-updates-description"
                disabled={busy} onClick={() => onPage(id)}>
                <span className="category-choice-icon"><Icon aria-hidden="true" /></span>
                <span className="category-choice-label">{label}</span>
                <span className="category-choice-description" id="choice-updates-description">{destination.description}</span>
              </button>
              <button type="button" className="category-update-usb" aria-label="Open USB Updates" title="Open USB Updates"
                disabled={busy} onClick={() => onPage(id, 'usb')}>
                <Usb aria-hidden="true" />
                <span>USB</span>
              </button>
            </div>
          );
          if ('importPage' in destination) return (
            <div key={id} className="category-choice category-choice--file" role="group" aria-label={label}
              data-page={id} data-selected={isSelected || undefined} data-disabled={busy || undefined} data-tone={tone} ref={scrollIntoView}>
              <button type="button" className="category-file-primary" aria-label={`Import ${label}`}
                disabled={busy} onClick={() => onPage(destination.importPage)}>
                <span className="category-file-heading">
                  <span className="category-choice-icon"><Icon aria-hidden="true" /></span>
                  <span className="category-choice-label">{label}</span>
                </span>
              </button>
              <button type="button" className="category-file-manage" aria-label={`${label} Library`} title={`${label} Library`}
                disabled={busy} onClick={() => onPage(id)}>
                <Folder aria-hidden="true" />
                <span>Library</span>
              </button>
            </div>
          );
          return (
            <button key={id} type="button" className={id === 'storage' ? 'category-choice category-choice--storage' : 'category-choice'}
              aria-label={label} aria-describedby={id === 'storage' ? 'storage-tile-summary' : `choice-${id}-description`} data-selected={isSelected || undefined}
              data-tone={tone}
              disabled={busy} onClick={() => onPage(id)} ref={scrollIntoView}>
              <span className="category-choice-icon"><Icon aria-hidden="true" /></span>
              <span className="category-choice-label">{label}</span>
              {destination.description && <span className="category-choice-description" id={`choice-${id}-description`}>{destination.description}</span>}
              {id === 'storage' && <StorageSummary />}
            </button>
          );
        })}
      </nav>
    </main>
  );
}

function WifiShortcut({ current, disabled, onClick }: { current: boolean; disabled: boolean; onClick: () => void }) {
  const [status, setStatus] = useState<WifiStatus | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    const refresh = async () => {
      try {
        const next = await fetchWifiStatus(AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]));
        if (!controller.signal.aborted) setStatus(next);
      } catch {
        if (!controller.signal.aborted) setStatus(null);
      }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void refresh(), 3000);
    };
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);

  const connected = status?.ok && status.connected;
  const label = connected ? 'Wi-Fi Connected' : status?.ok ? 'Wi-Fi Disconnected' : 'Wi-Fi Status Unavailable';
  const Icon = connected ? Wifi : WifiOff;
  return (
    <button className="nav-button" type="button" data-tone={connected ? 'green' : 'red'}
      aria-label={`${label}. Open Wi-Fi settings`} aria-current={current ? 'page' : undefined}
      title={status?.message || label} disabled={disabled} onClick={onClick}>
      <Icon aria-hidden="true" />
    </button>
  );
}

export function LaunchpadNavigation({
  page, homeCurrent, libraryTitle, busy, canGoBack, onBack, onHome, onPage, onTitle, onNetworkTitle, usbActive, usbDisabled, usbTitle, onUsb, houstonDisabled, houstonTitle, onHouston, onWifi, onUpdate, update, updateCurrent, powerDisabled, onPower,
}: {
  page: PageId;
  homeCurrent: boolean;
  libraryTitle: string;
  busy: boolean;
  canGoBack: boolean;
  onBack: () => void;
  onHome: () => void;
  onPage: (page: Category['id']) => void;
  onTitle: () => void;
  onNetworkTitle: () => void;
  usbActive: boolean;
  usbDisabled: boolean;
  usbTitle: string;
  onUsb: () => void;
  houstonDisabled: boolean;
  houstonTitle: string;
  onHouston: () => void;
  onWifi: () => void;
  onUpdate: () => void;
  update: UpdateStatus | null;
  updateCurrent: boolean;
  powerDisabled: boolean;
  onPower: () => void;
}) {
  const [indicator, setIndicator] = useState<OnlineUpdateStatus['indicator']>('unknown');
  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function refresh() {
      try {
        const result = await fetchOnlineUpdate();
        if (!stopped) setIndicator(result.online?.indicator ?? 'unknown');
      } catch { if (!stopped) setIndicator('unknown'); }
      if (!stopped) timer = window.setTimeout(refresh, 1000);
    }
    void refresh();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, []);
  const Badge = indicator === 'checking' ? LoaderCircle : indicator === 'ahead' ? CirclePlus : indicator === 'available' ? CircleAlert : null;
  const category = getCategory(page);
  const firmware = update?.firmware;
  const updateFailed = update?.state === 'failed' || firmware?.state === 'failed';
  const updatePending = update?.active || firmware?.active || update?.rebootRequired || firmware?.required || firmware?.pendingAfterReboot;
  const updateLabel = updateFailed ? 'Last Update Failed' : updatePending ? 'Update Needs Attention' : {
    ahead: 'Installed version is newer', current: 'Artemis is up to date', available: 'Update available',
    checking: 'Checking for updates', unknown: 'Wi-Fi update status unavailable',
  }[indicator];
  const title = isPageAlias(page) ? PAGE_TITLES[page] : category.pages.find(item => item.id === page)?.label ?? category.label;
  return (
    <header className="top-nav">
      <nav className="top-nav-groups" aria-label="Launchpad sections">
        <button className="nav-button" type="button" aria-label="Back" title="Back" disabled={busy || !canGoBack} onClick={onBack}>
          <ArrowLeft aria-hidden="true" />
        </button>
        <button className="nav-button" type="button" aria-label="Home" title="Home" aria-pressed={homeCurrent} disabled={busy} onClick={onHome}>
          <House aria-hidden="true" />
        </button>
        {GROUPS.map(({ id, label, icon: Icon }) => (
          <button key={id} className="nav-button" type="button" aria-label={label} title={label} aria-pressed={!homeCurrent && id === category.id}
            disabled={busy} onClick={() => onPage(id)}>
            <Icon aria-hidden="true" />
          </button>
        ))}
      </nav>
      <div className={libraryTitle ? 'top-nav-title top-nav-title--library' : 'top-nav-title'} aria-live="polite">
        <button type="button" className="top-nav-network-title" disabled={busy} onClick={() => {
          if (page === 'wifi') onNetworkTitle();
          else onTitle();
        }}>{libraryTitle || title}</button>
      </div>
      <nav className="top-nav-actions" aria-label="Device shortcuts">
        <button className="nav-button" type="button" data-tone="blue" aria-pressed={usbActive} aria-label={usbActive ? 'Finish USB Transfer' : 'Enable USB Transfer'}
          title={usbTitle} aria-description={usbActive ? 'USB transfer mode is on' : usbTitle} disabled={usbDisabled} onClick={onUsb}><Usb aria-hidden="true" /></button>
        <WifiShortcut current={page === 'wifi'} disabled={busy} onClick={onWifi} />
        <button className="nav-button" type="button" aria-label="Open Houston" title={houstonTitle}
          disabled={houstonDisabled} onClick={onHouston}>
          <img className="nav-houston-logo" src={toneLabLogo} alt="" draggable={false} />
        </button>
        <button className="nav-button update-shortcut" type="button" data-update={indicator} aria-description={updateLabel}
          aria-label="Open Wi-Fi Updates" aria-current={updateCurrent ? 'page' : undefined}
          title={updateLabel} disabled={busy} onClick={onUpdate}><Download aria-hidden="true" />{Badge && <Badge className="update-badge" aria-hidden="true" />}</button>
        <button className="nav-button" type="button" data-tone="red" aria-label="Power Options" title="Power Options" aria-haspopup="dialog"
          disabled={powerDisabled} onClick={onPower}><Power aria-hidden="true" /></button>
      </nav>
    </header>
  );
}
