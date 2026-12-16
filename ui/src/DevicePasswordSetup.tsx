import { useEffect, useRef, useState } from 'react';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { changeSshAccess } from './api';

export function DevicePasswordSetup({ firstBoot = false, onSaved, onCancel }: {
  firstBoot?: boolean; onSaved: () => void; onCancel: () => void;
}) {
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    form.current?.focus();
    return () => dismissOnScreenKeyboard();
  }, []);
  async function save() {
    if (busy) return;
    if (Array.from(password).length < 6 || new TextEncoder().encode(password).length > 128) {
      setError('Use at least 6 characters and at most 128 UTF-8 bytes.');
      return;
    }
    if (confirmation !== password) {
      setError('The passwords do not match. Enter them again.');
      setConfirmation('');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const result = await changeSshAccess('setup-password', password);
      if (!result.ssh.passwordConfigured) throw new Error('Unable to set the device password.');
      onSaved();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to set the device password.');
      setBusy(false);
    }
  }
  return <div className="file-dialog-backdrop ssh-dialog-backdrop">
    <form className="file-dialog ssh-dialog" role="dialog" aria-modal="true" tabIndex={-1} ref={form}
      aria-labelledby="device-password-title" data-osk-persistent="true" data-osk-keep-controls="true"
      onSubmit={event => { event.preventDefault(); void save(); }}
      onKeyDown={event => {
        if (event.key === 'Escape' && !busy) onCancel();
        if (event.key === 'Tab') {
          const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('input:enabled,button:enabled'));
          const index = controls.indexOf(document.activeElement as HTMLElement);
          event.preventDefault();
          controls[(index + (event.shiftKey ? -1 : 1) + controls.length) % controls.length]?.focus();
        }
      }}>
      <h2 id="device-password-title">Set Device Password</h2>
      <div className="ssh-dialog-body">
        <p>Use at least 6 characters. Enter this password when Terminal or an installer asks for sudo access. SSH stays unchanged.</p>
        <div className="ssh-password-fields">
          <label>Device Password<input type="password" autoComplete="new-password" value={password}
            disabled={busy} onChange={event => setPassword(event.target.value)} /></label>
          <label>Confirm Password<input type="password" autoComplete="new-password" value={confirmation}
            disabled={busy} onChange={event => setConfirmation(event.target.value)} /></label>
        </div>
        {error && <p className="ssh-dialog-error" role="alert">{error}</p>}
      </div>
      <div className="system-controls">
        <button type="button" className="secondary-nav-button" disabled={busy} onClick={onCancel}>{firstBoot ? 'Set Up Later' : 'Cancel'}</button>
        <button type="submit" className="secondary-nav-button secondary-nav-button--primary" disabled={busy || !password || !confirmation}>{busy ? 'Saving…' : 'Save Password'}</button>
      </div>
    </form>
  </div>;
}
