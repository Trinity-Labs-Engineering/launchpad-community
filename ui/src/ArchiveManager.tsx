import { useCallback, useEffect, useMemo, useState } from 'react';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { Archive, ListChecks, Pencil, RefreshCw, Trash2, Upload } from 'lucide-react';
import { deleteStorageArchives, fetchStorageArchives, renameStorageArchive } from './api';
import type { StorageArchive } from './types';
import { FileLibrary, LibraryAction, LibraryEntry, useLibrarySort } from './FileLibrary';

type ArchiveDialog =
  | { action: 'rename'; archive: StorageArchive }
  | { action: 'delete'; archives: StorageArchive[] };

function archiveName({ name }: StorageArchive) {
  return name.replace(/^artemis-houston-/, '').replace(/\.zip$/i, '');
}

function formatSize(bytes: number) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = Math.max(0, bytes);
  let index = 0;
  while (value >= 1024 && index < units.length - 1) { value /= 1024; index += 1; }
  return `${index === 0 || value >= 10 ? value.toFixed(0) : value.toFixed(1)} ${units[index]}`;
}

function formatDate(value: string) {
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp)
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(timestamp)
    : '';
}

export function ArchiveManager({ busy, updateActive, onBusyChange, onArchive, onRestore, dialogActive }: {
  busy: boolean;
  dialogActive: boolean;
  updateActive: boolean;
  onBusyChange: (label: string) => void;
  onArchive: () => void;
  onRestore: (archive: StorageArchive) => void;
}) {
  const [archives, setArchives] = useState<StorageArchive[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [local, setLocal] = useState(true);
  const [dialog, setDialog] = useState<ArchiveDialog | null>(null);
  const [name, setName] = useState('');
  const locked = busy || updateActive || saving || !local;

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const response = await fetchStorageArchives();
      setArchives(response.archives);
      setLocal(response.usb.localMounted && response.usb.mode !== 'usb');
      const available = new Set(response.archives.map(archive => archive.name));
      setSelected(current => new Set([...current].filter(item => available.has(item))));
    } catch (caught) {
      setArchives([]);
      setError(caught instanceof Error ? caught.message : 'Unable to read archives.');
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { if (!dialogActive && !busy) void load(); }, [load, dialogActive, busy]);

  const shown = useMemo(() => archives.filter(archive => archiveName(archive).toLowerCase().includes(query.trim().toLowerCase())), [archives, query]);
  const { sorted, sortControls } = useLibrarySort(shown, 'date', archiveName);
  const selectedArchives = useMemo(() => archives.filter(archive => selected.has(archive.name)), [archives, selected]);
  const allShownSelected = shown.length > 0 && shown.every(archive => selected.has(archive.name));

  const toggle = (archive: StorageArchive) => setSelected(current => {
    const next = new Set(current);
    if (next.has(archive.name)) next.delete(archive.name); else next.add(archive.name);
    return next;
  });
  const toggleShown = () => setSelected(current => {
    const next = new Set(current);
    shown.forEach(archive => allShownSelected ? next.delete(archive.name) : next.add(archive.name));
    return next;
  });
  const openRename = (archive: StorageArchive) => {
    setName(archiveName(archive)); setError(''); setDialog({ action: 'rename', archive });
  };
  const closeDialog = () => { if (!saving) { setDialog(null); setError(''); } };
  const saveRename = async () => {
    if (!dialog || dialog.action !== 'rename' || locked || !name.trim()) return;
    setSaving(true); setError(''); onBusyChange('Renaming archive…');
    try {
      const result = await renameStorageArchive(dialog.archive.name, name.trim());
      if (!result.ok) throw new Error(result.message || 'Unable to rename the archive.');
      setDialog(null); setSelected(new Set()); await load();
    } catch (caught) { setError(caught instanceof Error ? caught.message : 'Unable to rename the archive.'); }
    finally { setSaving(false); onBusyChange(''); }
  };
  const deleteSelection = async () => {
    if (!dialog || dialog.action !== 'delete' || locked) return;
    setSaving(true); setError(''); onBusyChange(`Deleting ${dialog.archives.length === 1 ? 'archive' : 'archives'}…`);
    try {
      const result = await deleteStorageArchives(dialog.archives.map(archive => archive.name));
      if (!result.ok) throw new Error(result.message || 'Unable to delete the selected archives.');
      setDialog(null); setSelected(new Set()); await load();
    } catch (caught) { setError(caught instanceof Error ? caught.message : 'Unable to delete the selected archives.'); }
    finally { setSaving(false); onBusyChange(''); }
  };

  return <FileLibrary page="storage" title="Archive Library" placeholder="Find An Archive" query={query} onSearch={setQuery} sortControls={sortControls}
    searchDisabled={!local} loading={loading}
    error={!dialog ? error || (!local ? 'Finish USB transfer to manage your archives.' : '') : undefined}
    actions={<>
      <LibraryAction icon={<Archive />} className="secondary-nav-button--primary" disabled={locked || loading} onClick={onArchive}>Create</LibraryAction>
      <LibraryAction icon={<Upload />} disabled={locked || loading || selectedArchives.length !== 1} onClick={() => onRestore(selectedArchives[0])}>Restore</LibraryAction>
      <LibraryAction icon={<ListChecks />} disabled={loading || locked || !shown.length}
        aria-pressed={allShownSelected} aria-label={allShownSelected ? 'Clear results' : 'Select all results'} onClick={toggleShown}>{allShownSelected ? 'Clear' : 'Select'}</LibraryAction>
      <LibraryAction icon={<RefreshCw />} disabled={loading || busy} onClick={() => void load()}>Refresh</LibraryAction>
      <LibraryAction icon={<Pencil />} disabled={loading || locked || selectedArchives.length !== 1} onClick={() => openRename(selectedArchives[0])}>Rename</LibraryAction>
      <LibraryAction icon={<Trash2 />} className="library-action--danger" count={selectedArchives.length} disabled={loading || locked || !selectedArchives.length}
        onClick={() => { setError(''); setDialog({ action: 'delete', archives: selectedArchives }); }}>
        Delete
      </LibraryAction>
    </>}
    dialog={dialog ? <div className="file-dialog-backdrop file-operation-backdrop"><section className="file-dialog file-operation-dialog" role="dialog" aria-modal="true" aria-labelledby="archive-dialog-title" onKeyDown={event => {
      if (event.key === 'Escape' && !saving) {
        dismissOnScreenKeyboard();
        closeDialog();
      }
    }}>
      <h2 id="archive-dialog-title">{dialog.action === 'rename' ? 'Rename Archive' : `Delete ${dialog.archives.length} ${dialog.archives.length === 1 ? 'Archive' : 'Archives'}?`}</h2>
      {dialog.action === 'rename'
        ? <input className="file-operation-field" aria-label="Archive name" placeholder="Archive Name" autoFocus autoComplete="off" disabled={saving} maxLength={120} value={name} onChange={event => setName(event.target.value)} />
        : <p>The selected {dialog.archives.length === 1 ? 'archive will' : 'archives will'} be permanently deleted.</p>}
      {error ? <p className="media-error" role="alert">{error}</p> : null}
      <div className="file-dialog-actions">
        <button type="button" className="action-button update-dialog-skip" disabled={saving} data-osk-dismiss="true" onClick={closeDialog}>Cancel</button>
        {dialog.action === 'rename'
          ? <button type="button" className="action-button action-button--primary" disabled={locked || !name.trim()} data-osk-dismiss="true" onClick={() => void saveRename()}>{saving ? 'Saving…' : 'Save'}</button>
          : <button type="button" className="action-button action-button--danger" disabled={locked} onClick={() => void deleteSelection()}>{saving ? 'Deleting…' : 'Delete'}</button>}
      </div>
    </section></div> : null}>
    {loading ? <div className="media-empty"><Archive /><h2>Loading Your Library…</h2></div> : sorted.length ? sorted.map(archive => {
      const name = archiveName(archive);
      return <LibraryEntry key={archive.name} name={name} description={`${formatSize(archive.size)} · ${formatDate(archive.addedAt ?? archive.modifiedAt)}`}
        icon={<Archive />} selection={{ label: `Select ${name}`, checked: selected.has(archive.name), disabled: locked, onChange: () => toggle(archive) }} />;
    }) : !error && local ? <div className="media-empty">
      <Archive /><h2>{query ? 'No Matching Archives.' : 'Your Archive Library Is Empty.'}</h2>
      <p>{query ? 'Try another name.' : 'Create an archive to back up your Artemis data.'}</p>
    </div> : null}
  </FileLibrary>;
}
