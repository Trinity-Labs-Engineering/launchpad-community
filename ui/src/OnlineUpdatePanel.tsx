import { ArrowRight, Download, RefreshCw } from 'lucide-react';
import type { ReactNode } from 'react';
import type { OnlineUpdateStatus } from './types';
import { WizardCard } from './Wizard';

export function OnlineUpdatePanel({ online, busy, local, updateLocked, error, statusAction, onCheck, onDownload, onCancel, onInstall, onShowStatus }: {
  online: OnlineUpdateStatus | null; busy: boolean; local: boolean; updateLocked: boolean;
  error?: string;
  statusAction: ReactNode;
  onCheck: () => void; onDownload: () => void; onCancel: () => void; onInstall: () => void; onShowStatus: () => void;
}) {
  const state = online?.state;
  const ready = state === 'ready' && !online?.active;
  const checking = state === 'checking';
  const downloading = state === 'downloading' || Boolean(online?.active && !checking);
  const release = online?.release && state !== 'up_to_date' && state !== 'ahead' ? online.release : null;
  const version = release?.version || 'the downloaded update';
  const progress = Math.floor(online?.progress || 0);
  const instruction = updateLocked ? 'View update status to continue.'
    : online?.cancelRequested && online.active ? 'Wait for the update request to cancel.'
    : checking ? 'Wait while Artemis checks for updates.'
    : downloading ? 'Keep Artemis connected to Wi-Fi during the download.'
    : state === 'failed' ? online?.message || 'Check for updates to try again.'
    : !local ? 'Make sure storage is mounted on Artemis before continuing.'
    : ready ? `Install ${version} when you’re ready.`
    : release ? `Review space for ${version} (${(release.size / 1024 ** 3).toFixed(2)} GB).`
    : state === 'ahead' ? 'Your installed version is newer than the published release.'
    : state === 'up_to_date' ? 'Artemis is up to date.'
    : state === 'cancelled' ? 'Check for updates to start again.'
    : 'Connect Artemis to Wi-Fi, then check for updates.';

  let actions: ReactNode;
  if (updateLocked) {
    actions = <button className="media-button media-button--primary" disabled={busy} onClick={onShowStatus}>View Update<ArrowRight /></button>;
  } else if (checking || downloading) {
    actions = <button className="media-button" disabled={busy || online?.cancelRequested} onClick={onCancel}>
      {online?.cancelRequested ? 'Cancelling…' : downloading ? 'Cancel Download' : 'Cancel Check'}
    </button>;
  } else {
    actions = <>
      {statusAction}
      {online && !release && state !== 'up_to_date' && state !== 'ahead' && <button className="media-button media-button--primary" disabled={busy || !local} onClick={onCheck}>
        <RefreshCw />{state && state !== 'idle' ? 'Check Again' : 'Check for Updates'}
      </button>}
      {ready ? <button className="media-button media-button--primary online-release-action" disabled={busy || !local} onClick={onInstall}><Download />Install Update</button>
        : release ? <button className="media-button media-button--primary online-release-action" disabled={busy || !local} onClick={onDownload}>Review Space<ArrowRight /></button> : null}
    </>;
  }
  return <WizardCard instruction={instruction} error={updateLocked ? undefined : error} actions={actions}>
    {downloading && !updateLocked && <div className="online-download-progress">
      <span aria-hidden="true">{progress}%</span>
      <div className="update-progress-track" role="progressbar" aria-label="Bundle download" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}>
        <span style={{ width: `${progress}%` }} />
      </div>
    </div>}
  </WizardCard>;
}
