import { ConnectionTile } from './DeviceTools';
import { useEffect, useMemo, useState } from 'react';
import { Download, Play, RefreshCw, Trash2 } from 'lucide-react';
import { fetchPackages } from './api';
import { KineticCarousel, PositionDots } from './Carousel';
import { ConfirmationDialog } from './ConfirmationDialog';
import { SlideDetails } from './SlideDetails';
import { SlideIcon } from './SlideIcon';
import type { PackageAction, PackageEntry } from './types';

export function usePackageCatalog(suspended: boolean, showingPackages: boolean) {
  const [result, setResult] = useState<{ entries: PackageEntry[]; error?: string } | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    setLoading(true);
    if (suspended) return;
    const controller = new AbortController();
    void fetchPackages(controller.signal).then(result => {
      if (!controller.signal.aborted) setResult({ entries: result.packages ?? [] });
    }).catch(error => {
      if (!controller.signal.aborted) {
        setResult({ entries: [], error: error instanceof Error ? error.message : 'Unable to load packages.' });
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [suspended, showingPackages]);

  return useMemo(() => ({
    entries: result?.entries ?? [],
    loading,
    error: result?.error,
  }), [loading, result]);
}

export function getPackagePrimaryAction(entry: PackageEntry) {
  const action = entry.installed ? 'launch' : 'install';
  return entry.actions.includes(action) ? action : undefined;
}

interface PackageControls {
  busy: boolean;
  onAction: (entry: PackageEntry, action: PackageAction) => void;
  onRemove: (entry: PackageEntry) => void;
}

export function PackageTile({ entry, busy, onAction, onRemove }: PackageControls & {
  entry: PackageEntry;
}) {
  const primaryAction = getPackagePrimaryAction(entry);
  if (entry.key === 'vnc' && entry.installed) return <ConnectionTile tool="vnc" title={entry.title} description={entry.description} notes={entry.notes} busy={busy}>
    {entry.actions.includes('remove') && <button className="action-button action-button--danger package-remove" disabled={busy} onClick={() => onRemove(entry)}>Remove</button>}
    {entry.actions.includes('update') && <button className="action-button package-update" disabled={busy} onClick={() => onAction(entry,'update')}>Update</button>}
  </ConnectionTile>;
  return (
    <article className="launch-tile launch-tile--centered-action package-card">
      <div className="slide-heading">
        <SlideIcon id={entry.key} />
        <div className={`slide-heading-copy${['musescore4', 'mixing-station'].includes(entry.key) ? ' slide-heading-copy--compact' : ''}`}><h2>{entry.title}</h2></div>
      </div>
      <SlideDetails id={entry.key} description={entry.description} setup={entry.notes} />
      <div className="package-actions" data-no-swipe="true">
        {entry.actions.includes('remove') && (
          <button type="button" className="action-button action-button--danger package-remove" disabled={busy} onClick={() => onRemove(entry)}>
            <Trash2 aria-hidden="true" /> {entry.installed ? 'Remove' : 'Clean Up'}
          </button>
        )}
        {primaryAction && (
          <button type="button" className={`action-button action-button--primary package-${primaryAction}`} disabled={busy} onClick={() => onAction(entry, primaryAction)}>
            {primaryAction === 'launch' ? <><Play aria-hidden="true" /> Launch</> : <><Download aria-hidden="true" /> Install</>}
          </button>
        )}
        {entry.installed && entry.actions.includes('update') && (
          <button type="button" className="action-button package-update" disabled={busy} onClick={() => onAction(entry, 'update')}>
            <RefreshCw aria-hidden="true" /> Update
          </button>
        )}
      </div>
    </article>
  );
}

export function PackagesPage({ entries, error, loading, activeIndex, busy, onMove, onAction, onRemove }: PackageControls & {
  entries: PackageEntry[];
  error?: string;
  loading: boolean;
  activeIndex: number;
  onMove: (direction: -1 | 1) => void;
}) {
  return (
    <main className="page page--tiles packages-page">
      {entries.length > 0 ? (
        <KineticCarousel
          label="AppMan Packages"
          items={entries}
          activeIndex={activeIndex}
          onMove={onMove}
          getKey={entry => entry.key}
          renderItem={entry => <PackageTile entry={entry} busy={busy} onAction={onAction} onRemove={onRemove} />}
        />
      ) : (
        <div className="packages-message">
          {loading ? <p role="status">Checking packages…</p> : error ? <p role="alert">{error}</p> : <p>All packages are installed.</p>}
        </div>
      )}
      <PositionDots count={entries.length} activeIndex={activeIndex} />
    </main>
  );
}

export function PackageRemovalDialog({ entry, busy, onCancel, onConfirm }: {
  entry: PackageEntry;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return <ConfirmationDialog
    title={entry.installed ? `Remove ${entry.title}?` : `Clean Up ${entry.title}?`}
    description={entry.installed ? 'AppMan will remove this package and clear any incomplete downloads for it.' : 'AppMan will clear incomplete downloads for this package.'}
    icon={<Trash2 size={30} aria-hidden="true" />}
    confirmLabel={entry.installed ? 'Remove Package' : 'Clean Up'}
    danger
    busy={busy}
    onCancel={onCancel}
    onConfirm={onConfirm}
  />;
}
