import { ChoiceStepper } from './ChoiceStepper';
import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { ArrowRight, Download, Usb } from 'lucide-react';
import { fetchOnlineUpdate, onlineUpdateAction, deleteFileEntries, fetchSavedBundles, type SavedBundle, setUsbTransferEnabled } from './api';
import { formatFileSize } from './fileSize';
import { Eject } from './MediaPages';
import { OnlineUpdatePanel } from './OnlineUpdatePanel';
import { usePageBack } from './PageBack';
import { UpdateDialog, UpdateProgressBar } from './UpdateDialog';
import { useUsbStatus } from './UsbStatus';
import { useWizardPreview, WizardCard, WizardSteps } from './Wizard';
import type { ApiResult, OnlineUpdateStatus, UpdateStatus } from './types';
import './updates.css';

type Step = 'space' | 'connect' | 'copy' | 'eject' | 'install' | 'status';
const STEPS = [
  { id: 'space', label: 'Space', instruction: 'Delete Old Update Bundle?' },
  { id: 'connect', label: 'Connect', instruction: 'Connect Artemis to your computer with a USB data cable.' },
  { id: 'copy', label: 'Copy', instruction: 'Copy the new .raucb bundle into Updates on the ARTEMIS drive.' },
  { id: 'eject', label: 'Eject', instruction: 'Eject ARTEMIS on your computer before finishing USB transfer.' },
  { id: 'install', label: 'Install', instruction: 'Install the saved update when you’re ready.' },
] as const;

const WIFI_STEPS = [
  { label: 'Release', instruction: 'Review the published Artemis release.', action: 'Review Release' },
  { label: 'Space', instruction: STEPS[0].instruction, action: 'Review Space' },
  { label: 'Download', instruction: 'Keep Artemis connected to Wi-Fi during the download.', action: 'Download Update' },
  { label: 'Install', instruction: 'Install the downloaded update when you’re ready.', action: 'Install Update' },
] as const;

export type UpdateTab = 'usb' | 'wifi';

export function UpdatesPage({ busy, update, tab, previousUsbBundle, onBusyChange, onStartUpdate, onShowStatus }: {
  busy: boolean;
  update: UpdateStatus | null;
  tab: UpdateTab;
  previousUsbBundle: RefObject<string>;
  onBusyChange: (label: string) => void;
  onStartUpdate: (path: string) => Promise<ApiResult>;
  onShowStatus: () => void;
}) {
  const [online, setOnline] = useState<OnlineUpdateStatus | null>(null);
  const [step, setStep] = useState<Step>('space');
  const [preparation, setPreparation] = useState<'pending' | 'ready' | 'failed'>('pending');
  const [bundle, setBundle] = useState<SavedBundle | null>(null);
  const [bundles, setBundles] = useState<SavedBundle[]>([]);
  const [deleting, setDeleting] = useState<SavedBundle | null>(null);
  const [wifiSpace, setWifiSpace] = useState(false);
  const { usb, setUsb, error: usbError, refresh } = useUsbStatus();
  const [error, setError] = useState('');
  const [ejected, setEjected] = useState(false);
  const [working, setWorking] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const operation = useRef(false);
  const acknowledgedFailure = useRef(false);
  const local = usb?.mode === 'local' && usb.localMounted;
  const shared = usb?.mode === 'usb' || (usb?.installed === true && !usb.localMounted);
  const updateLocked = Boolean(update?.active || update?.firmware?.active || update?.rebootRequired || update?.firmware?.required || update?.firmware?.pendingAfterReboot);
  const updateFailed = update?.state === 'failed' || update?.firmware?.state === 'failed';
  const locked = busy || working || updateLocked || Boolean(online?.active);
  const hasUpdateStatus = update && (update.state !== 'idle' || update.firmware?.required || update.firmware?.active || update.firmware?.state === 'failed' || update.recovery?.detected || update.release?.detected);

  useEffect(() => {
    let stopped = false;
    let timer: number;
    const poll = async () => {
      try {
        const result = await fetchOnlineUpdate();
        if (!stopped) setOnline(result.online);
      } catch { /* Explicit update actions expose request errors. */ }
      if (!stopped) timer = window.setTimeout(() => void poll(), 750);
    };
    void poll();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, []);

  useEffect(() => {
    if (tab === 'usb' && shared && !updateLocked) {
      setStep(current => current === 'eject' ? current : 'copy');
      setEjected(false);
    }
  }, [tab, shared, updateLocked]);

  useEffect(() => {
    if (tab === 'usb' && (updateLocked || (!shared && updateFailed))) {
      acknowledgedFailure.current = false;
      setStep('status');
    }
    // A job-state change can reopen status, but remounting after USB transfer
    // must still let the wizard prepare the newly copied bundle.
  }, [tab, updateLocked, updateFailed]);

  const perform = useCallback(async (label: string, action: () => Promise<void>, allowOnline = false) => {
    if (operation.current || busy || working || updateLocked || (online?.active && !allowOnline)) return;
    operation.current = true;
    setWorking(true);
    onBusyChange(label);
    setError('');
    try { await action(); }
    catch (caught) { setError(caught instanceof Error ? caught.message : 'Unable to complete this step.'); }
    finally {
      operation.current = false;
      setWorking(false);
      onBusyChange('');
    }
  }, [busy, working, updateLocked, online?.active, onBusyChange]);

  useEffect(() => {
    if (!local || !update || preparation !== 'pending') return;
    if (tab === 'wifi' && !wifiSpace) return;
    if (tab === 'usb' && (step !== 'space' && step !== 'install' || updateFailed && !acknowledgedFailure.current)) return;
    void perform('Checking saved bundles…', async () => {
      try {
        const result = await fetchSavedBundles(tab === 'usb' ? previousUsbBundle.current : '');
        if (!result.ok) throw new Error(result.message || 'Unable to prepare the saved update.');
        if (tab === 'usb') previousUsbBundle.current = '';
        setBundles(result.bundles);
        setBundle(result.bundles[0] || null);
        setPreparation('ready');
        if (tab === 'usb' && step === 'install' && !result.bundles.length) setStep('space');
      } catch (caught) {
        setPreparation('failed');
        throw caught;
      }
    });
  }, [tab, wifiSpace, step, local, update, preparation, updateFailed, previousUsbBundle, perform]);

  const changeStep = (next: Step) => {
    setError('');
    setEjected(false);
    setStep(next);
  };
  usePageBack(!deleting && !confirming && (wifiSpace || (tab === 'usb' && (step === 'eject' || step === 'connect'))), () => {
    if (tab === 'wifi') setWifiSpace(false);
    else changeStep(step === 'eject' ? 'copy' : 'space');
  });

  const transfer = (enabled: boolean) => {
    if (!enabled && !ejected) return;
    void perform(enabled ? 'Enabling USB…' : 'Returning storage to Artemis…', async () => {
      try {
        const result = await setUsbTransferEnabled(enabled);
        setUsb(result.usb);
        if (!result.ok || (enabled ? result.usb.mode !== 'usb' : result.usb.mode !== 'local' || !result.usb.localMounted)) {
          throw new Error(result.message || 'Storage is not ready. Please try again.');
        }
        if (enabled) {
          previousUsbBundle.current = bundle?.path || '';
        } else {
          acknowledgedFailure.current = true;
          setBundle(null);
          setPreparation('pending');
        }
        changeStep(enabled ? 'copy' : 'install');
      } catch (caught) { void refresh(); throw caught; }
    });
  };
  const runOnline = (action: 'check' | 'download' | 'cancel') => {
    if (action !== 'cancel' && !local) return;
    void perform('Contacting update service…', async () => {
      const result = await onlineUpdateAction(action);
      setOnline(result.online);
      setWifiSpace(false);
    }, action === 'cancel');
  };
  const chosen = tab === 'wifi'
    ? online?.state === 'ready' && online.path ? { name: online.release?.version || online.path, path: online.path } : null
    : bundle;
  const install = () => {
    if (!local || !chosen || !update) return;
    void perform('Starting update…', async () => {
      const result = await onStartUpdate(chosen.path);
      if (!result.ok) throw new Error(result.message || 'Unable to start the update.');
      setConfirming(false);
      setStep('status');
    });
  };
  const showInstall = () => { setError(''); setConfirming(true); };
  const usbIndex = step === 'status' ? STEPS.length - 1 : STEPS.findIndex(item => item.id === step);
  const wifiIndex = updateLocked || online?.state === 'ready' ? 3
    : online?.state === 'downloading' ? 2 : wifiSpace ? 1 : 0;
  const preview = useWizardPreview(tab === 'wifi' ? wifiIndex : usbIndex,
    tab === 'wifi' ? WIFI_STEPS.length : STEPS.length, !working && !confirming && !deleting, tab);
  const shownStep = preview.isPreview && tab === 'usb' ? STEPS[preview.index].id : step;
  const stepLocked = locked || preview.isPreview;
  const reviewSpace = tab === 'usb' ? shownStep === 'space' : preview.index === 1;
  const ready = !stepLocked && local && preparation === 'ready';
  const deleteBundle = () => {
    if (!ready || !deleting) return;
    void perform('Deleting bundle…', async () => {
      const result = await deleteFileEntries('updates', [deleting.path]);
      if (!result.ok) throw new Error(result.message || 'Unable to delete the saved bundle.');
      setDeleting(null);
      setPreparation('pending');
    });
  };
  const stepError = preview.isPreview || confirming ? undefined : error || usbError ||
    (tab === 'usb' && shownStep === 'connect' && usb && !usb.available ? usb.message : undefined);
  const statusAction = hasUpdateStatus && !preview.isPreview && <button className="media-button media-button--quiet"
    disabled={busy || working} onClick={onShowStatus}>Update Status</button>;
  const usbInstruction = preview.isPreview ? STEPS[preview.index].instruction
    : shownStep === 'status' ? 'View update status to continue.'
    : online?.active ? 'Wait for the Wi-Fi update to finish before using USB.'
    : shownStep === 'install' && preparation === 'pending' ? 'Checking for a saved update…'
    : shownStep === 'install' && bundles.length > 1 ? 'Choose a bundle to install.'
    : shownStep === 'install' && bundle ? `Install ${bundle.name} when you’re ready.`
    : STEPS[usbIndex].instruction;

  return <main className="media-page updates-page wizard-page" aria-label={tab === 'wifi' ? 'Wi-Fi updates' : 'USB updates'} {...preview.swipe}>
    <p className="media-footnote">Keep Artemis powered on.</p>
    {reviewSpace ? <WizardCard
      instruction={preview.isPreview ? STEPS[0].instruction : !local ? 'Mount the transfer drive on Artemis to review saved bundles.'
        : preparation === 'pending' ? 'Checking saved bundles…'
        : !bundles.length ? 'No saved bundles to delete.' : STEPS[0].instruction}
      error={stepError}
      actions={<>
        {preparation === 'failed' ? <button className="media-button" disabled={stepLocked || !local}
          onClick={() => setPreparation('pending')}>Try Again</button> : null}
        {bundles.length > 0 && <>
          <button className="media-button media-button--danger" disabled={!ready || !bundle}
            onClick={() => { setError(''); setDeleting(bundle); }}>Delete Bundle</button>
          {tab === 'usb' && <button className="media-button" disabled={!ready}
            onClick={() => changeStep('install')}>Use Saved Bundle</button>}
        </>}
        <button className="media-button media-button--primary" disabled={!ready}
          onClick={() => tab === 'usb' ? changeStep('connect') : runOnline('download')}>
          {tab === 'usb' ? 'Continue' : 'Download Update'}
        </button>
      </>}>
      {!preview.isPreview && preparation === 'ready' && bundle && <div className="update-bundle-details">
        {bundles.length > 1 ? <ChoiceStepper label="Saved Bundle" value={bundle.path} disabled={!ready}
          onChange={value => setBundle(bundles.find(item => item.path === value) || null)}
          options={bundles.map(item => ({ value: item.path, label: item.path }))} />
          : <span>{bundle.path}</span>}
        <small>{formatFileSize(bundle.size)}</small>
      </div>}
    </WizardCard> : tab === 'wifi' ? (
      preview.isPreview ? <WizardCard instruction={WIFI_STEPS[preview.index].instruction} actions={
        <button className="media-button media-button--primary" disabled>{WIFI_STEPS[preview.index].action}</button>
      } />
      : <OnlineUpdatePanel online={online} busy={busy || working} local={Boolean(local)} updateLocked={updateLocked}
          error={stepError} statusAction={statusAction} onCheck={() => runOnline('check')} onDownload={() => { setError(''); setPreparation('pending'); setWifiSpace(true); }}
          onCancel={() => runOnline('cancel')} onInstall={showInstall} onShowStatus={onShowStatus} />
    ) : (
      <WizardCard instruction={usbInstruction} error={stepError} actions={<>
        {shownStep === 'status' ? <>
          {!updateLocked && <button className="media-button media-button--quiet" disabled={busy || working}
            onClick={() => {
              acknowledgedFailure.current = true;
              setPreparation('pending');
              changeStep('space');
            }}>New USB Update</button>}
          <button className="media-button media-button--primary" disabled={busy || working} onClick={onShowStatus}>View Update<ArrowRight /></button>
        </> : null}
        {shownStep === 'install' ? <>
          <button className="media-button media-button--quiet" disabled={stepLocked || !local || !bundle}
            onClick={() => changeStep('space')}><Usb />Copy a New Bundle</button>
          <button className="media-button media-button--primary" disabled={!ready || !update || !bundle} onClick={showInstall}>
            <Download />Install Update
          </button>
        </> : null}
        {shownStep === 'connect' ? <>
          <button className="media-button media-button--primary media-button--usb" disabled={stepLocked || !usb?.available || preparation !== 'ready'}
                onClick={() => transfer(true)}><Usb />Enable USB</button>
          {usbError && !preview.isPreview && <button className="media-button media-button--quiet" disabled={stepLocked}
            onClick={() => void refresh()}>Check Storage</button>}
        </> : null}
        {shownStep === 'copy' ? <button className="media-button media-button--primary" disabled={stepLocked || !usb}
          onClick={() => changeStep('eject')}>I’ve Finished Copying<ArrowRight /></button> : null}
        {shownStep === 'eject' ? <>
          <button type="button" className="transfer-confirm" role="switch" aria-checked={ejected} disabled={stepLocked}
            onClick={() => setEjected(!ejected)}><span className="transfer-switch" aria-hidden="true" />Ejected</button>
          <button className="media-button media-button--primary media-button--usb" disabled={stepLocked || !ejected || !usb}
            onClick={() => transfer(false)}><Eject />Finish USB</button>
        </> : null}
      </>}>
        {shownStep === 'install' && !preview.isPreview && bundles.length > 1 &&
          <ChoiceStepper label="Bundle to Install" value={bundle?.path || ''} disabled={!ready}
            onChange={value => setBundle(bundles.find(item => item.path === value) || null)}
            options={bundles.map(item => ({ value: item.path, label: item.path }))} />}
        {shownStep === 'install' && preparation === 'failed' && <button className="media-button" disabled={stepLocked || !local}
          onClick={() => setPreparation('pending')}>Try Again</button>}
      </WizardCard>
    )}
    <WizardSteps labels={tab === 'wifi' ? WIFI_STEPS.map(item => item.label) : STEPS.map(item => item.label)} index={preview.index}
      label={tab === 'wifi' ? 'Wi-Fi Update Progress' : 'USB Update Progress'} onSelect={preview.select} disabled={working || confirming || Boolean(deleting)} />
    {deleting && <UpdateDialog title="Delete This Bundle?"
      onSkip={working ? undefined : () => {
        setDeleting(null);
        if (error) setPreparation('pending');
        setError('');
      }}
      action={<button className="action-button action-button--danger" disabled={!ready} onClick={deleteBundle}>Delete Bundle</button>}>
      <p>This bundle will be permanently deleted.</p>
      <p className="update-dialog-notes">{deleting.path}</p>
      {error && <p className="update-dialog-error" role="alert">{error}</p>}
    </UpdateDialog>}
    {confirming ? (
      <UpdateDialog title="Install Update?"
        onSkip={working || update?.active || update?.firmware?.active ? undefined : () => { setConfirming(false); setError(''); }}
        action={<button type="button" className="action-button action-button--primary" disabled={locked || !local || !update || !chosen} onClick={install}>
          {working ? 'Please Wait…' : 'Install Now'}
        </button>}
      >
        <p>Keep Artemis powered on.</p>
        {working ? <UpdateProgressBar label="Starting Installation" /> : null}
        {error ? <p className="update-dialog-error" role="alert">{error}</p> : null}
        {chosen ? <p className="update-install-bundle" title={chosen.name}>{chosen.name}</p> : null}
      </UpdateDialog>
    ) : null}
  </main>;
}
