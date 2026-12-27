import { useEffect, useRef, useState } from 'react';
import { History, PanelsTopLeft, Wrench } from 'lucide-react';
import { recoveryAction } from './api';

const repairs = {
  browser: {
    title: 'Fresh Browser', Icon: PanelsTopLeft,
    detail: 'Try Launchpad with a clean browser until restart. Your saved profile and sign-ins stay on the device.',
  },
  rebuild: {
    title: 'Rebuild Launchpad', Icon: Wrench,
    detail: 'Restore the bundled interface and use a fresh browser until restart. Keep your sounds and settings.',
  },
  rollback: {
    title: 'Roll Back Update', Icon: History,
    detail: 'Restart from the other verified system slot. Shared files and firmware stay in place.',
  },
};

type Repair = keyof typeof repairs;

export function RecoveryActions({ busy, system = false }: { busy: boolean; system?: boolean }) {
  const [selected, select] = useState<Repair | null>(null);
  return <>
    {(Object.keys(repairs) as Repair[]).filter(key => !system || key === 'rollback').map(key => {
      const { title, detail, Icon } = repairs[key];
      return <button type="button" key={key} disabled={busy} onClick={() => select(key)}
        className={system ? 'secondary-nav-button' : 'repair-action'}>
        <Icon aria-hidden="true" /><span>{title}</span>{!system && <small>{detail}</small>}
      </button>;
    })}
    {selected && <Review action={selected} close={() => select(null)} />}
  </>;
}

function Review({ action, close }: { action: Repair; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [slots, setSlots] = useState<Awaited<ReturnType<typeof recoveryAction>>>();
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState('');
  const rollback = action === 'rollback';
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    let active = true;
    if (rollback) void recoveryAction('inspect').then(info => {
      if (active) setSlots(info);
    }).catch(error => { if (active) setResult(error.message); });
    return () => { active = false; element.close(); };
  }, [rollback]);
  async function confirm() {
    if (pending || (rollback && !slots?.target)) return;
    setPending(true);
    try {
      const response = await recoveryAction(action, slots?.target);
      setResult(response.message || 'Operation complete.');
    } catch (error) {
      setResult(error instanceof Error ? error.message : 'Unable to complete recovery.');
    } finally { setPending(false); }
  }
  const { title, detail } = repairs[action];
  return <dialog ref={dialog} className="file-dialog repair-dialog" aria-labelledby="repair-title"
    onCancel={event => { event.preventDefault(); if (!pending) close(); }}>
    <h2 id="repair-title">{title}</h2>
    <p role="status">{result || (pending ? 'Please wait. Keep Artemis powered on.' :
      rollback && !slots ? 'Checking system slots…' : detail)}</p>
    {!result && !pending && slots?.target && <p>Save your work first. Artemis will switch from {slots.current} to {slots.target}{slots.version && <> ({slots.version})</>}.</p>}
    <div className="file-dialog-actions">
      <button type="button" className="action-button" disabled={pending} onClick={close}>{result ? 'Close' : 'Cancel'}</button>
      {!result && <button type="button" className="action-button action-button--primary"
        onClick={confirm} disabled={pending || (rollback && !slots?.target)}>{rollback ? 'Roll Back and Restart' : title}</button>}
    </div>
  </dialog>;
}
