import { usePageBack } from './PageBack';
import { useUsbStatus } from './UsbStatus';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { ListChecks, Pencil, RefreshCw, Trash2, Usb } from 'lucide-react';
import { ApiRequestError, deleteFileEntries, fetchAssetLibrary, renameFileEntry } from './api';
import type { AssetLibraryEntry } from './types';
import { ImportWizard, type MediaProps } from './MediaPages';
import { FileLibrary, formatLibraryDay, LibraryAction, LibraryEntry, useLibrarySort } from './FileLibrary';
import { IrIcon, NamIcon } from './HoustonImportIcons';

type AssetKind = 'nam' | 'ir';
type AssetProps = MediaProps & { kind: AssetKind };
type AssetDialog =
  | { action: 'rename'; entry: AssetLibraryEntry }
  | { action: 'delete'; entries: AssetLibraryEntry[] };

const assetName = (entry: AssetLibraryEntry) => entry.name.replace(/\.[^.]+$/, '');
const entryKey = (entry: AssetLibraryEntry) => `${entry.category}:${entry.path}`;

export function AssetPage(props: AssetProps) {
  const [importing, setImporting] = useState(false);
  const closeImport = () => setImporting(false);
  usePageBack(importing, closeImport);
  return importing
    ? <ImportWizard {...props} />
    : <AssetLibrary {...props} onImport={() => setImporting(true)} />;
}

function AssetLibrary({ kind, busy, updateActive, onBusyChange, onImport }: AssetProps & { onImport: () => void }) {
  const { usb, error: usbError, refresh } = useUsbStatus();
  const [entries, setEntries] = useState<AssetLibraryEntry[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [dialog, setDialog] = useState<AssetDialog | null>(null);
  const [name, setName] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const generation = useRef(0);
  const dialogRef = useRef<HTMLElement>(null);
  const local = usb?.mode === 'local' && usb.localMounted;
  const locked = busy || saving || updateActive || !local;
  const title = kind.toUpperCase();
  const Icon = kind === 'nam' ? NamIcon : IrIcon;
  const load = useCallback(async () => {
    const request = ++generation.current;
    setLoading(true); setError('');
    try {
      const result = await fetchAssetLibrary(kind);
      if (request === generation.current) {
        setEntries(result.entries);
        const available = new Set(result.entries.map(entryKey));
        setSelectedKeys(current => new Set([...current].filter(key => available.has(key))));
      }
    } catch (caught) {
      if (request === generation.current) {
        setEntries([]); setSelectedKeys(new Set());
        setError(caught instanceof Error ? caught.message : 'Unable to read your library.');
      }
    } finally { if (request === generation.current) setLoading(false); }
  }, [kind]);
  useEffect(() => {
    if (local) void load();
    else { generation.current++; setEntries([]); setSelectedKeys(new Set()); setDialog(null); }
    return () => { generation.current++; };
  }, [local, load]);

  useEffect(() => {
    if (!dialog) return;
    const previousFocus = document.activeElement;
    const surface = dialogRef.current;
    surface?.querySelector<HTMLElement>('input, button')?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !pending.current) {
        dismissOnScreenKeyboard();
        setDialog(null);
        setError('');
      }
      if (event.key !== 'Tab' || !surface) return;
      const controls = Array.from(surface.querySelectorAll<HTMLElement>('input:not(:disabled), button:not(:disabled)'));
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('keydown', handleKey);
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus();
    };
  }, [dialog]);

  const selected = useMemo(() => entries.filter(entry => selectedKeys.has(entryKey(entry))), [entries, selectedKeys]);
  const shown = useMemo(() => entries.filter(entry => `${entry.name} ${entry.group}`.toLowerCase().includes(query.toLowerCase())), [entries, query]);
  const { sorted, sortControls } = useLibrarySort(shown, 'name', assetName);
  const shownSelected = shown.length > 0 && shown.every(entry => selectedKeys.has(entryKey(entry)));
  const closeDialog = () => { setDialog(null); setError(''); };
  const openRename = (entry: AssetLibraryEntry) => {
    setName(assetName(entry)); setConfirmed(false); setError(''); setDialog({ entry, action: 'rename' });
  };
  const openDelete = () => {
    if (!selected.length) return;
    setError(''); setDialog({ entries: selected, action: 'delete' });
  };
  const toggleSelected = (entry: AssetLibraryEntry) => {
    const key = entryKey(entry);
    setSelectedKeys(current => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  };
  const toggleShown = () => {
    setSelectedKeys(current => {
      const next = new Set(current);
      shown.forEach(entry => shownSelected ? next.delete(entryKey(entry)) : next.add(entryKey(entry)));
      return next;
    });
  };
  const refreshDialogEntries = (latestEntries: AssetLibraryEntry[], activeDialog: AssetDialog) => {
    if (activeDialog.action === 'rename') {
      const latest = latestEntries.find(entry => entryKey(entry) === entryKey(activeDialog.entry));
      if (latest) setDialog({ ...activeDialog, entry: latest });
      return;
    }
    const keys = new Set(activeDialog.entries.map(entryKey));
    const latest = latestEntries.filter(entry => keys.has(entryKey(entry)));
    if (latest.length) setDialog({ action: 'delete', entries: latest }); else setDialog(null);
  };
  const handleSaveError = async (caught: unknown, activeDialog: AssetDialog) => {
    // A preset may have acquired a reference since the list was opened. Refresh
    // the choices instead of bypassing the server's deletion safeguard.
    if (activeDialog.action === 'delete' || (caught instanceof ApiRequestError && caught.status === 409)) {
      try {
        const result = await fetchAssetLibrary(kind);
        setEntries(result.entries);
        const available = new Set(result.entries.map(entryKey));
        setSelectedKeys(current => new Set([...current].filter(key => available.has(key))));
        refreshDialogEntries(result.entries, activeDialog);
        setConfirmed(false);
      } catch { /* Keep the original action error visible for retry. */ }
    }
    setError(caught instanceof Error ? caught.message : 'Unable to update your library.');
  };
  const saveRename = async () => {
    if (!dialog || dialog.action !== 'rename' || pending.current || locked || (dialog.entry.presetUsages?.length && !confirmed)) return;
    const activeDialog = dialog;
    pending.current = true; setSaving(true); setError(''); onBusyChange('Updating your library…');
    try {
      const extension = activeDialog.entry.name.match(/\.[^.]+$/)?.[0] || '';
      const result = await renameFileEntry(activeDialog.entry.category, activeDialog.entry.path, name.trim() + extension);
      if (!result.ok) throw new Error(result.message || 'Unable to rename this file.');
      setDialog(null); await load();
    } catch (caught) { await handleSaveError(caught, activeDialog); }
    finally { pending.current = false; setSaving(false); onBusyChange(''); }
  };
  const deleteSelection = async (deleteReferenced: boolean) => {
    if (!dialog || dialog.action !== 'delete' || pending.current || locked) return;
    const activeDialog = dialog;
    const targets = deleteReferenced
      ? activeDialog.entries
      : activeDialog.entries.filter(entry => !entry.presetUsages?.length);
    if (!targets.length) return;
    pending.current = true; setSaving(true); setError('');
    onBusyChange(targets.length === 1 ? `Deleting ${targets[0].name}…` : `Deleting ${targets.length} files…`);
    try {
      const groups = new Map<AssetLibraryEntry['category'], string[]>();
      targets.forEach(entry => groups.set(entry.category, [...(groups.get(entry.category) || []), entry.path]));
      const requests = [...groups].flatMap(([category, paths]) => {
        const chunks = Array.from({ length: Math.ceil(paths.length / 500) }, (_, index) => paths.slice(index * 500, (index + 1) * 500));
        return chunks.map(pathsChunk => deleteFileEntries(category, pathsChunk, deleteReferenced));
      });
      const results = await Promise.all(requests);
      const failed = results.find(result => !result.ok);
      if (failed) throw new Error(failed.message || 'Unable to delete the selected files.');
      setDialog(null); setSelectedKeys(new Set()); await load();
    } catch (caught) { await handleSaveError(caught, activeDialog); }
    finally { pending.current = false; setSaving(false); onBusyChange(''); }
  };

  const deleteEntries = dialog?.action === 'delete' ? dialog.entries : [];
  const referencedEntries = deleteEntries.filter(entry => entry.presetUsages?.length);
  const unreferencedEntries = deleteEntries.filter(entry => !entry.presetUsages?.length);
  const referencedPresets = [...new Set(referencedEntries.flatMap(entry => entry.presetUsages?.map(usage => usage.name) || []))].sort((a, b) => a.localeCompare(b));

  return <FileLibrary page={kind} title={`${title} Library`} placeholder={kind === 'nam' ? 'Find A Capture' : 'Find An Impulse Response'}
    query={query} onSearch={setQuery} sortControls={sortControls} searchDisabled={!local} loading={Boolean(local && loading)} error={!dialog && local ? error : undefined}
    actions={<>
      <LibraryAction icon={<Usb />} className="secondary-nav-button--primary" disabled={busy || updateActive} onClick={onImport}>
        {usb?.mode === 'usb' ? 'Finish' : 'Import'}
      </LibraryAction>
      <LibraryAction icon={<ListChecks />} disabled={loading || locked || !shown.length}
        aria-pressed={shownSelected} aria-label={shownSelected ? 'Clear results' : 'Select all results'} onClick={toggleShown}>{shownSelected ? 'Clear' : 'Select'}</LibraryAction>
      <LibraryAction icon={<RefreshCw />} disabled={Boolean(local && loading) || busy} onClick={() => void (local ? load() : refresh())}>Refresh</LibraryAction>
      <LibraryAction icon={<Pencil />} disabled={loading || locked || selected.length !== 1} onClick={() => openRename(selected[0])}>Rename</LibraryAction>
      <LibraryAction icon={<Trash2 />} className="library-action--danger" count={selected.length} disabled={loading || locked || !selected.length} onClick={openDelete}>
        Delete
      </LibraryAction>
    </>}
    dialog={dialog ? <div className="file-dialog-backdrop file-operation-backdrop">
      <section ref={dialogRef} className="file-dialog file-operation-dialog" role="dialog" aria-modal="true" aria-labelledby="asset-dialog-title">
        <h2 id="asset-dialog-title">{dialog.action === 'rename' ? `Rename ${title}` : `Delete ${deleteEntries.length} ${title} ${deleteEntries.length === 1 ? 'File' : 'Files'}?`}</h2>
        {dialog.action === 'rename' ? <>
          <input className="file-operation-field" aria-label="File name" placeholder="File Name" autoComplete="off" disabled={saving} value={name} onChange={event => setName(event.target.value)} />
          {dialog.entry.presetUsages?.length ? <button type="button" className="media-button file-operation-confirmation" data-osk-dismiss="true"
            aria-pressed={confirmed} disabled={saving} onClick={() => setConfirmed(!confirmed)}>
            <span aria-hidden="true">{confirmed ? '✓' : '○'}</span>
            <span>Renaming may break {dialog.entry.presetUsages.length === 1 ? 'a preset' : `${dialog.entry.presetUsages.length} presets`}.</span>
          </button> : null}
        </> : <>
          <p>The selected files will be permanently deleted.</p>
          {referencedEntries.length ? <details className="file-dialog-warning">
            <summary>{referencedEntries.length} selected {referencedEntries.length === 1 ? 'file is' : 'files are'} used by presets.</summary>
            <p>Deleting these files leaves {referencedPresets.join(', ')} with missing {kind === 'nam' ? 'models' : 'impulse responses'}.</p>
          </details> : null}
        </>}
        {error ? <p className="media-error" role="alert">{error}</p> : null}
        <div className="file-dialog-actions">
          <button type="button" className="action-button update-dialog-skip" disabled={saving} data-osk-dismiss="true" onClick={closeDialog}>Cancel</button>
          {dialog.action === 'rename'
            ? <button type="button" className="action-button action-button--primary" disabled={locked || !name.trim() || Boolean(dialog.entry.presetUsages?.length && !confirmed)} data-osk-dismiss="true" onClick={() => void saveRename()}>{saving ? 'Saving…' : 'Save'}</button>
            : <>
              {referencedEntries.length > 0 && unreferencedEntries.length > 0 ? <button type="button" className="action-button" aria-label="Delete unused files" disabled={locked} onClick={() => void deleteSelection(false)}>Unused</button> : null}
              <button type="button" className="action-button action-button--danger" aria-label={referencedEntries.length ? 'Delete all selected files' : undefined} disabled={locked} onClick={() => void deleteSelection(referencedEntries.length > 0)}>{saving ? 'Deleting…' : referencedEntries.length && unreferencedEntries.length ? 'All' : 'Delete'}</button>
            </>}
        </div>
      </section>
    </div> : null}>
    {!local ? <div className="media-empty">
      <Usb /><h2>{usb?.mode === 'usb' ? 'Finish Your USB Transfer.' : usb || usbError ? 'Library Unavailable.' : 'Checking Your Library…'}</h2>
      <p>{usb?.mode === 'usb' ? 'Eject the drive on your computer, then finish the guided transfer to manage your library.' : usbError || usb?.message}</p>
    </div> : loading ? <div className="media-empty"><Icon /><h2>Loading Your Library…</h2></div> : sorted.length ? sorted.map(entry => (
      <LibraryEntry key={entryKey(entry)} name={assetName(entry)} icon={<Icon />}
        description={[entry.category === 'imports' ? 'Awaiting import' : '', entry.group || (kind === 'nam' ? 'NAM capture' : 'Impulse response'), formatLibraryDay(entry)].filter(Boolean).join(' · ')}
        selection={{ label: `Select ${entry.name}`, checked: selectedKeys.has(entryKey(entry)), disabled: locked, onChange: () => toggleSelected(entry) }} />
    )) : !error ? <div className="media-empty">
      <Icon /><h2>{query ? 'No Matching Files.' : `Your ${title} Library Is Empty.`}</h2>
      <p>{query ? 'Try another name.' : 'Use the guided USB transfer to add your first files.'}</p>
    </div> : null}
  </FileLibrary>;
}
