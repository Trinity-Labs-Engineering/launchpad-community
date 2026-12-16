import { usePageBack } from './PageBack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { ArrowRight, AudioLines, ChevronLeft, Download, ListChecks, Pencil, RefreshCw, Trash2, Usb } from 'lucide-react';
import { deleteFileEntries, fetchAudioLibrary, fetchSamples, type SampleEntry, renameFileEntry, setUsbTransferEnabled } from './api';
import { isUsbTransferActive, useUsbStatus } from './UsbStatus';
import type { AudioLibraryEntry } from './types';
import { FileLibrary, formatLibraryDay, LibraryAction, LibraryEntry, useLibrarySort } from './FileLibrary';
import { RecordingIcon } from './HoustonImportIcons';
import { useWizardPreview, WizardCard, WizardSteps } from './Wizard';
import './media.css';

type TransferKind = 'nam' | 'ir' | 'recordings' | 'tracks';
const IMPORT_STEPS = ['prepare', 'copy', 'eject', 'done'] as const;
const IMPORT_LABELS = ['Prepare', 'Copy', 'Eject', 'Play'] as const;
type Step = 'discover' | typeof IMPORT_STEPS[number];
export type MediaProps = { busy: boolean; updateActive: boolean; onBusyChange: (label: string) => void; onOpenHouston: () => void; onOpenToneWebsite?: () => void; toneWebsiteDisabled?: boolean };
const audioName = (entry: AudioLibraryEntry) => entry.kind === 'recording' ? entry.name : entry.name.replace(/\.[^.]+$/, '');
const audioEntryKey = (entry: AudioLibraryEntry) => `${entry.category}:${entry.path}`;

const GUIDES = {
  nam: { label: 'NAM', copy: 'Copy your unzipped .nam files into Imports/NAM on the ARTEMIS drive.', done: 'Open Houston to use your captures.' },
  ir: { label: 'IR', copy: 'Copy your unzipped .wav files into Imports/IR on the ARTEMIS drive.', done: 'Open Houston and select your impulse response.' },
  tracks: { label: 'Tracks', copy: 'Copy WAV, MP3 or FLAC files into Recordings on the ARTEMIS drive.', done: 'Open Houston to import your backing track into the recorder.' },
  recordings: { label: 'Recordings', copy: 'Copy loop folders from Recordings to your computer or add WAV files to Imports/Samples on the ARTEMIS drive.', done: 'Open your recordings library to use your files.' },
};

export function Eject() {
  return <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true"><path d="m12 4 8 10H4Z" /><path d="M4 18h16v3H4z" /></svg>;
}

export function ImportWizard({ kind, busy, updateActive, onBusyChange, onOpenHouston, onOpenToneWebsite, toneWebsiteDisabled, onClose, closeLabel = 'Back to recordings' }: MediaProps & { kind: TransferKind; onClose?: () => void; closeLabel?: string }) {
  const { usb, setUsb, error: statusError, refresh } = useUsbStatus();
  const [step, setStep] = useState<Step>(kind === 'recordings' || kind === 'tracks' ? 'prepare' : 'discover');
  const [ejected, setEjected] = useState(false);
  const [error, setError] = useState('');
  const [working, setWorking] = useState(false);
  const operation = useRef(false);
  const guide = GUIDES[kind];
  const active = isUsbTransferActive(usb);
  const locked = busy || working || updateActive;
  useEffect(() => {
    if (active) setStep(current => current === 'discover' || current === 'prepare' || current === 'done' ? 'copy' : current);
  }, [active]);

  const transfer = async (enabled: boolean) => {
    if (operation.current || locked || (!enabled && !ejected)) return;
    operation.current = true;
    setWorking(true); setError('');
    onBusyChange(enabled ? 'Enabling USB…' : 'Returning storage to Artemis…');
    try {
      const result = await setUsbTransferEnabled(enabled);
      setUsb(result.usb);
      if (!result.ok || (enabled ? result.usb.mode !== 'usb' : result.usb.mode !== 'local' || !result.usb.localMounted)) {
        throw new Error(result.message || 'Storage is not ready yet. Please try again.');
      }
      setStep(enabled ? 'copy' : 'done'); setEjected(false);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'USB transfer failed. Please try again.');
      void refresh();
    } finally { operation.current = false; setWorking(false); onBusyChange(''); }
  };
  const steps: readonly Step[] = kind === 'recordings' || kind === 'tracks' ? IMPORT_STEPS : ['discover', ...IMPORT_STEPS];
  const labels = kind === 'recordings' || kind === 'tracks' ? IMPORT_LABELS : ['Discover', ...IMPORT_LABELS];
  const current = steps.indexOf(step);
  const preview = useWizardPreview(current, steps.length, !working);
  const shown = steps[preview.index];
  const disabled = locked || preview.isPreview;
  const instruction = shown === 'discover' ? `Find ${kind === 'nam' ? 'captures' : 'impulse responses'} on TONE3000 or transfer files from your computer.`
    : shown === 'prepare' ? 'Connect Artemis to your computer with a USB-C data cable.'
    : shown === 'copy' ? guide.copy
    : shown === 'eject' ? 'Eject ARTEMIS on your computer before finishing USB transfer.'
    : onClose ? 'You can safely unplug the USB cable.' : guide.done;
  const stepError = preview.isPreview ? undefined : error || statusError ||
    (updateActive ? 'Finish the current update before using USB transfer.'
      : shown === 'prepare' && usb && !usb.available ? usb.message : undefined);

  return <main className="media-page transfer-page wizard-page" aria-label={`${guide.label} USB transfer`} {...preview.swipe}>
    <p className="media-footnote">Keep Artemis powered on.</p>
    <WizardCard instruction={instruction} error={stepError} actions={<>
      {shown === 'discover' ? <>
        <button type="button" className="media-button" aria-label="Open TONE3000 website" disabled={disabled || toneWebsiteDisabled || !onOpenToneWebsite}
          onClick={onOpenToneWebsite}>Open Website</button>
        <button type="button" className="media-button media-button--primary media-button--usb" disabled={disabled}
          onClick={() => setStep('prepare')}><Usb />Transfer from Computer</button>
      </> : null}
      {shown === 'prepare' ? <>
        {kind !== 'recordings' && kind !== 'tracks' ? <button className="media-button media-button--quiet" disabled={disabled || active}
          onClick={() => setStep('discover')}><ChevronLeft />Back</button> : null}
        <button className="media-button media-button--primary media-button--usb" disabled={disabled || !usb?.available}
          onClick={() => void transfer(true)}><Usb />{working ? 'Enabling…' : 'Enable USB'}</button>
      </> : null}
      {shown === 'copy' ? <button className="media-button media-button--primary" disabled={disabled || !usb}
        onClick={() => { setEjected(false); setStep('eject'); }}>I’ve Finished Copying<ArrowRight /></button> : null}
      {shown === 'eject' ? <>
        <button className="media-button media-button--quiet" disabled={disabled}
          onClick={() => { setEjected(false); setStep('copy'); }}><ChevronLeft />Back</button>
        <button type="button" className="transfer-confirm" role="switch" aria-checked={ejected} disabled={disabled}
            onClick={() => setEjected(!ejected)}><span className="transfer-switch" aria-hidden="true" />Ejected</button>
        <button className="media-button media-button--primary media-button--usb" disabled={disabled || !ejected || !usb}
          onClick={() => void transfer(false)}><Eject />{working ? 'Finishing…' : 'Finish USB Transfer'}</button>
      </> : null}
      {shown === 'done' ? <>
        <button className="media-button media-button--quiet" disabled={disabled} onClick={() => setStep('prepare')}>Transfer More</button>
        <button className="media-button media-button--primary" disabled={disabled || usb?.mode !== 'local' || !usb.localMounted}
          onClick={onClose ?? onOpenHouston}>{onClose ? closeLabel : 'Open Houston'}<ArrowRight /></button>
      </> : null}
      {statusError && !preview.isPreview ? <button className="media-button media-button--quiet" disabled={disabled}
        onClick={() => void refresh()}><RefreshCw />Retry</button> : null}
    </>} />
    <WizardSteps labels={labels} index={preview.index} label="Import Progress" onSelect={preview.select} disabled={working} />
  </main>;
}

export function RecordingsPage(props: MediaProps) {
  const { usb, error: usbError, refresh: refreshUsb } = useUsbStatus();
  const [transfer, setTransfer] = useState(false);
  const [samples, setSamples] = useState(false);
  usePageBack(transfer || samples, () => {
    if (transfer) { setTransfer(false); void refreshUsb(); }
    else setSamples(false);
  });
  const [entries, setEntries] = useState<AudioLibraryEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<{ entry: AudioLibraryEntry; action: 'rename' } | { entries: AudioLibraryEntry[]; action: 'delete' } | null>(null);
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const generation = useRef(0);
  const dialogRef = useRef<HTMLElement>(null);
  const local = usb?.mode === 'local' && usb.localMounted;
  const load = useCallback(async () => {
    const request = ++generation.current;
    setLoading(true); setError('');
    try {
      const result = await fetchAudioLibrary();
      if (generation.current === request) {
        setEntries(result.entries);
        const available = new Set(result.entries.filter(entry => entry.manageable).map(audioEntryKey));
        setSelectedKeys(current => new Set([...current].filter(key => available.has(key))));
      }
    } catch (caught) { if (generation.current === request) { setEntries([]); setSelectedKeys(new Set()); setError(caught instanceof Error ? caught.message : 'Unable to load recordings.'); } }
    finally { if (generation.current === request) setLoading(false); }
  }, []);
  useEffect(() => {
    if (local && !transfer) void load();
    else { generation.current++; setEntries([]); setSelectedKeys(new Set()); setDialog(null); }
    return () => { generation.current++; };
  }, [local, transfer, load]);
  useEffect(() => {
    if (!dialog) return;
    const previousFocus = document.activeElement;
    const surface = dialogRef.current;
    surface?.querySelector<HTMLElement>('input, button')?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !pending.current) {
        dismissOnScreenKeyboard();
        setDialog(null);
        setError('');
      }
      if (event.key !== 'Tab' || !surface) return;
      const controls = Array.from(surface.querySelectorAll<HTMLElement>('input:not(:disabled), button:not(:disabled)'));
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus();
    };
  }, [dialog]);
  const selected = useMemo(() => entries.filter(entry => selectedKeys.has(audioEntryKey(entry))), [entries, selectedKeys]);
  const shown = useMemo(() => entries.filter(entry => entry.name.toLowerCase().includes(query.toLowerCase())), [entries, query]);
  const { sorted, sortControls } = useLibrarySort(shown, 'date', audioName);
  const selectableShown = shown.filter(entry => entry.manageable);
  const shownSelected = selectableShown.length > 0 && selectableShown.every(entry => selectedKeys.has(audioEntryKey(entry)));
  const locked = props.busy || saving || props.updateActive || !local;
  const toggleSelected = (entry: AudioLibraryEntry) => setSelectedKeys(current => {
    const next = new Set(current);
    const key = audioEntryKey(entry);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const toggleShown = () => setSelectedKeys(current => {
    const next = new Set(current);
    selectableShown.forEach(entry => shownSelected ? next.delete(audioEntryKey(entry)) : next.add(audioEntryKey(entry)));
    return next;
  });
  const saveRename = async () => {
    if (!dialog || dialog.action !== 'rename' || pending.current || locked || !name.trim()) return;
    pending.current = true; setSaving(true); props.onBusyChange('Updating your library…'); setError('');
    try {
      const { entry } = dialog;
      const result = await renameFileEntry(entry.category, entry.path, entry.kind === 'recording' ? name.trim() : name.trim() + (entry.name.match(/\.[^.]+$/)?.[0] || ''));
      if (!result.ok) throw new Error(result.message || 'Unable to update this item.');
      setDialog(null); await load();
    } catch (caught) { setError(caught instanceof Error ? caught.message : 'Unable to update this item.'); }
    finally { pending.current = false; setSaving(false); props.onBusyChange(''); }
  };
  const deleteSelection = async () => {
    if (!dialog || dialog.action !== 'delete' || pending.current || locked) return;
    const targets = dialog.entries;
    pending.current = true; setSaving(true); setError('');
    props.onBusyChange(targets.length === 1 ? `Deleting ${targets[0].name}…` : `Deleting ${targets.length} sounds…`);
    try {
      const groups = new Map<AudioLibraryEntry['category'], string[]>();
      targets.forEach(entry => groups.set(entry.category, [...(groups.get(entry.category) || []), entry.path]));
      for (const [category, paths] of groups) {
        for (let offset = 0; offset < paths.length; offset += 500) {
          const result = await deleteFileEntries(category, paths.slice(offset, offset + 500));
          if (!result.ok) throw new Error(result.message || 'Unable to delete the selected sounds.');
        }
      }
      setDialog(null); setSelectedKeys(new Set()); await load();
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : 'Unable to delete the selected sounds.';
      try {
        const result = await fetchAudioLibrary();
        setEntries(result.entries);
        const available = new Set(result.entries.filter(entry => entry.manageable).map(audioEntryKey));
        setSelectedKeys(current => new Set([...current].filter(key => available.has(key))));
        const remaining = targets.filter(entry => available.has(audioEntryKey(entry)));
        setDialog(remaining.length ? { action: 'delete', entries: remaining } : null);
      } catch { /* Keep the original deletion error visible for retry. */ }
      setError(message);
    } finally { pending.current = false; setSaving(false); props.onBusyChange(''); }
  };
  if (transfer) return <ImportWizard {...props} kind="recordings" closeLabel={samples ? 'Back to Samples' : 'Back to Recordings'} onClose={() => { setTransfer(false); void refreshUsb(); }} />;
  if (samples) return <SamplesPage {...props} local={Boolean(local)} close={() => setSamples(false)} transfer={() => setTransfer(true)} />;
  const deleteEntries = dialog?.action === 'delete' ? dialog.entries : [];
  const deleteLoops = deleteEntries.filter(entry => entry.kind === 'recording').length;
  const openRename = () => {
    const [entry] = selected;
    setError('');
    setName(audioName(entry));
    setDialog({ entry, action: 'rename' });
  };

  return <FileLibrary page="recordings" title="Recordings Library" placeholder="Find A Sound"
    query={query} onSearch={setQuery} sortControls={sortControls} searchDisabled={!local} loading={Boolean(local && loading)} error={!dialog && local ? error : undefined}
    actions={<>
      <LibraryAction icon={<Usb />} className="secondary-nav-button--primary" disabled={props.busy || props.updateActive}
        aria-label={usb?.mode === 'usb' ? 'Finish USB Transfer' : 'USB Transfer'}
        onClick={() => setTransfer(true)}>{usb?.mode === 'usb' ? 'Finish' : 'Transfer'}</LibraryAction>
      <LibraryAction icon={<AudioLines />} disabled={props.busy || saving} onClick={() => setSamples(true)}>Samples</LibraryAction>
      <LibraryAction icon={<ListChecks />} disabled={loading || locked || !selectableShown.length}
        aria-pressed={shownSelected} aria-label={shownSelected ? 'Clear results' : 'Select all results'} onClick={toggleShown}>{shownSelected ? 'Clear' : 'Select'}</LibraryAction>
      <LibraryAction icon={<RefreshCw />} disabled={Boolean(local && loading) || props.busy} onClick={() => void (local ? load() : refreshUsb())}>Refresh</LibraryAction>
      <LibraryAction icon={<Pencil />} disabled={loading || locked || selected.length !== 1} onClick={openRename}>Rename</LibraryAction>
      <LibraryAction icon={<Trash2 />} className="library-action--danger" count={selected.length} disabled={loading || locked || !selected.length}
        onClick={() => { setError(''); setDialog({ action: 'delete', entries: selected }); }}>
        Delete
      </LibraryAction>
    </>}
    dialog={dialog ? <div className="file-dialog-backdrop file-operation-backdrop">
      <section ref={dialogRef} className="file-dialog file-operation-dialog" role="dialog" aria-modal="true" aria-labelledby="audio-dialog-title">
        <h2 id="audio-dialog-title">{dialog.action === 'rename' ? 'Rename Sound' : `Delete ${deleteEntries.length} ${deleteEntries.length === 1 ? 'Sound' : 'Sounds'}?`}</h2>
        {dialog.action === 'rename'
          ? <input className="file-operation-field" aria-label="Sound name" placeholder="Sound Name" autoComplete="off" disabled={saving} value={name} onChange={event => setName(event.target.value)} />
          : <p>{deleteLoops ? 'Permanently deletes the selected audio and all tracks in the selected loops.' : 'The selected audio will be permanently deleted.'}</p>}
        {error ? <p className="media-error" role="alert">{error}</p> : null}
        <div className="file-dialog-actions">
          <button type="button" className="action-button update-dialog-skip" disabled={saving} data-osk-dismiss="true" onClick={() => { setDialog(null); setError(''); }}>Cancel</button>
          <button type="button" className={`action-button action-button--${dialog.action === 'delete' ? 'danger' : 'primary'}`}
            disabled={locked || (dialog.action === 'rename' && !name.trim())} data-osk-dismiss="true"
            onClick={() => void (dialog.action === 'rename' ? saveRename() : deleteSelection())}>
            {dialog.action === 'rename' ? (saving ? 'Saving…' : 'Save') : (saving ? 'Deleting…' : 'Delete')}
          </button>
        </div>
      </section>
    </div> : null}>
    {!local ? <div className="media-empty">
      <Usb /><h2>{usb?.mode === 'usb' ? 'Your Computer Has the Drive.' : usb ? 'Storage Is Unavailable.' : usbError ? 'Unable to Check Storage.' : 'Checking Your Library…'}</h2>
      <p>{usb?.mode === 'usb' ? 'Finish USB transfer to see your recordings and samples again.' : usbError || usb?.message}</p>
    </div> : loading ? <div className="media-empty"><RecordingIcon /><h2>Loading Your Library…</h2></div> : sorted.length ? sorted.map(entry => {
      const isLoop = entry.kind === 'recording';
      const name = audioName(entry);
      const kind = isLoop ? 'Houston loop' : entry.category === 'imports' ? 'Imported sample' : 'Saved sample';

      return <LibraryEntry key={audioEntryKey(entry)} name={name} description={[kind, formatLibraryDay(entry)].filter(Boolean).join(' · ')} icon={<RecordingIcon />}
        selection={entry.manageable ? {
          label: `Select ${entry.name}`, checked: selectedKeys.has(audioEntryKey(entry)), disabled: locked, onChange: () => toggleSelected(entry),
        } : undefined} />;
    }) : !error ? <div className="media-empty">
      <RecordingIcon />
      <h2>{query ? 'No Matching Sounds.' : 'Your Recordings Library Is Empty.'}</h2>
      <p>{query ? 'Try another name.' : 'Save a loop in Houston, or use USB transfer to add your first samples.'}</p>
    </div> : null}
  </FileLibrary>;
}

const sampleName = (entry: SampleEntry) => entry.name;

function SamplesPage({ busy, updateActive, local, close, transfer, onBusyChange }: MediaProps & {
  local: boolean; close: () => void; transfer: () => void;
}) {
  const [entries, setEntries] = useState<SampleEntry[]>([]);
  const [query, setQuery] = useState('');
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(true);
  const pending = useRef(false);
  const shown = useMemo(() => entries.filter(item => item.name.toLowerCase().includes(query.toLowerCase())), [entries, query]);
  const { sorted, sortControls } = useLibrarySort(shown, 'date', sampleName);
  const locked = busy || updateActive || loading;
  const load = async (copy: boolean) => {
    if (pending.current) return;
    pending.current = true;
    setLoading(true);
    setMessage('');
    if (copy) onBusyChange('Importing Samples…');
    try {
      const result = await fetchSamples(copy);
      setEntries(result.entries);
      setMessage(result.message);
      if (copy) setQuery('');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Unable to open Samples. Try again.');
    } finally {
      if (copy) onBusyChange('');
      pending.current = false;
      setLoading(false);
    }
  };
  useEffect(() => { void load(false); }, []);
  return <FileLibrary page="recordings" title="Samples" placeholder="Find A Sample" query={query} onSearch={setQuery}
    sortControls={sortControls} loading={loading} actions={<>
      <LibraryAction icon={<ChevronLeft />} onClick={close} disabled={busy}>Recordings</LibraryAction>
      <LibraryAction icon={<Usb />} disabled={locked} onClick={transfer}>{local ? 'USB Transfer' : 'Finish Transfer'}</LibraryAction>
      <LibraryAction icon={<Download />} className="secondary-nav-button--primary" disabled={!local || locked}
        onClick={() => void load(true)}>Import Samples</LibraryAction>
      <LibraryAction icon={<RefreshCw />} disabled={locked} onClick={() => void load(false)}>Refresh</LibraryAction>
    </>} dialog={message && <button className="sample-result" onClick={() => setMessage('')}><span role="status">{message}</span> ×</button>}>
    {!loading && !sorted.length ? <div className="media-empty">
      <AudioLines />
      <h2>{query ? 'No Matching Samples' : 'Add Your First Sample'}</h2>
      <p>{query ? 'Try another name.' : 'Copy PCM WAV files to Imports/Samples on ARTEMIS. Finish USB Transfer, then tap Import Samples. Use mono or stereo clips up to 60 seconds and 32 MiB.'}</p>
    </div> : null}
    {sorted.map(item => <LibraryEntry key={item.name} name={item.name} icon={<AudioLines />}
      description={item.name.length > 22 ? '…' + item.name.slice(-22) : formatLibraryDay(item)} />)}
  </FileLibrary>;
}
