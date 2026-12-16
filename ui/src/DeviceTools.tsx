import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import { SlideDetails } from './SlideDetails';
import { SlideIcon } from './SlideIcon';
import { ArrowLeft, ArrowRight, Check, CheckCheck, CircleUserRound, Eye, EyeOff, FolderGit2, GitBranch, KeyRound, Link2, LoaderCircle, LockKeyhole, Mail, RotateCw, Terminal, TriangleAlert, X } from 'lucide-react';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import './conversion.css';

async function request<T>(tool: string, action: string, body = {}): Promise<T> {
  const response = await fetch(`/api/device-tools/${tool}/${action}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.message || 'Device request failed.');
  return result;
}

export async function conversionEligible() {
  const result = await request<{ eligible: boolean }>('prod-to-dev', 'eligibility');
  return result.eligible === true;
}

type Connection = { active: boolean; code?: string; host?: string; username?: string; password?: string; addresses?: string[]; message?: string };

export function ConnectionTile({ tool, title, description, notes, busy, children }: {
  tool: 'vnc' | 'shuttle'; title: string; description: string; notes: string[]; busy: boolean; children?: ReactNode;
}) {
  const [state, setState] = useState<Connection>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const version = useRef(0);
  useEffect(() => {
    let closed = false;
    let timer: number;
    async function poll() {
      const generation = version.current;
      try {
        const result = await request<Connection>(tool, 'status');
        if (!closed && generation === version.current) setState(result);
      } catch (e) { if (!closed) setError(String(e)); }
      if (!closed) timer = window.setTimeout(poll, 1500);
    }
    void poll();
    return () => { closed = true; clearTimeout(timer); };
  }, [tool]);
  async function change() {
    setPending(true); setError(''); version.current++;
    try { setState(await request<Connection>(tool, state?.active ? 'stop' : 'start')); }
    catch (e) { setError(String(e)); }
    finally { version.current++; setPending(false); }
  }
  const code = state?.code;
  return <article className="launch-tile launch-tile--centered-action package-card">
    <div className="slide-heading"><SlideIcon id={tool}/><div className="slide-heading-copy"><h2>{title}</h2></div></div>
    {state?.active || state?.message || error ? <>
      <section className="slide-description slide-details connection-details" aria-live="polite">
        {error && <div role="alert">{error}</div>}
        {code && <><strong>{code.slice(0,4)} {code.slice(4)}</strong><div>Expires in two minutes.</div>{state.host && <div>{state.host}</div>}</>}
        {state?.addresses?.map(address => <div key={address}>{address}</div>)}
        {state?.message}
      </section>
      {code && <section className="slide-setup connection-qr"><QRCodeSVG title="Shuttle Pairing Code" value={`artemis-shuttle://pair/${code}`} marginSize={4}/></section>}
      {state?.password && <section className="slide-setup connection-credentials"><h3>TigerVNC Login</h3><div>Username<br/><strong>{state.username}</strong></div><div>Password<br/><strong>{state.password}</strong></div></section>}
    </> : <SlideDetails id={tool} description={description} setup={notes}/>}
    <div className="package-actions" data-no-swipe="true">
      {children}
      <button type="button" data-connection-action className="action-button action-button--primary package-launch" disabled={busy || pending || !state} onClick={change}>
        {state?.active ? (tool === 'vnc' ? 'Stop' : 'Cancel') : (tool === 'vnc' ? 'Launch' : 'Pair')}
      </button>
    </div>
  </article>;
}

type Conversion = { identity: { email: string; name: string }; publicKey: string; target: string; started: boolean; running: boolean;
  complete: boolean; failed: boolean; stage: string; tail: string[]; message: string; index: number; count: number; log: string };

export function ConversionWizard({ onClose }: { onClose: () => void }) {
  const [state, setState] = useState<Conversion>();
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [page, setPage] = useState(0);
  const [editing, setEditing] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const resumePasswordEditing = useRef(false);
  useLayoutEffect(() => {
    if (resumePasswordEditing.current) {
      document.getElementById('conversion-sudo')?.focus({ preventScroll: true });
      resumePasswordEditing.current = false;
    }
  }, [showPassword]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let closed = false;
    request<Conversion>('prod-to-dev', 'open').then(result => {
      if (closed) return;
      setState(result); setName(result.identity.name); setEmail(result.identity.email);
    }).catch(e => { if (!closed) setError(String(e)); });
    return () => { closed = true; };
  }, []);
  useEffect(() => {
    if (!state?.running) return;
    const timer = window.setTimeout(() => {
      request<Conversion>('prod-to-dev','status').then(setState).catch(e => { setError(String(e)); setState(undefined); });
    }, 1000);
    return () => clearTimeout(timer);
  }, [state]);
  async function perform(action: string) {
    setBusy(true); setError('');
    try {
      const body = action === 'setup' ? { name, email } : action === 'close' ? {} : { password };
      const result = await request<Conversion>('prod-to-dev', action, body);
      if (action === 'close') onClose();
      else { setState(result); if (action === 'setup') setPage(1); }
    } catch (e) { setError(String(e)); }
    finally { setBusy(false); setPassword(''); setShowPassword(false); }
  }
  const step = state?.started ? 3 : page;
  const steps = ['Identity', 'SSH Key', 'Review', 'Conversion'];
  const authorize = state?.failed || state?.complete || step === 2;
  const title = ['Git Identity', 'Register Your SSH Key', 'Review Replacement', state?.stage][step];
  const advance = () => {
    if (step === 0) void perform('setup');
    if (step === 1) setPage(2);
    if (step === 2) void perform('replace');
    if (state?.failed) void perform('retry');
    if (state?.complete) void perform('reboot');
  };
  const nextLabel = ['Save Identity', 'Continue', 'Replace and Start', state?.failed ? 'Retry Command' : 'Reboot'][step];
  const field = (id: string, label: string, value: string, change: (value: string) => void, icon: ReactNode) => {
    const secret = id === 'sudo';
    const props = {
      id: 'conversion-' + id, value, disabled: !state || busy,
      autoComplete: 'off', autoCapitalize: 'none', spellCheck: false,
      onFocus: () => setEditing(id),
    };
    return <div className="conversion-field" data-editing={editing === id}>
      <label htmlFor={props.id}>{icon}{label}</label>
      <div className="conversion-entry">
        {secret && !showPassword
          ? <input {...props} type="password" onChange={event => change(event.target.value)} />
          : <textarea {...props} rows={1} maxLength={secret ? undefined : 200} inputMode={id === 'email' ? 'email' : 'text'}
              onChange={event => change(event.target.value.replace(/[\r\n]/g, ''))}
              onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); dismissOnScreenKeyboard(); } }} />}
        {secret && <button className="conversion-eye" type="button" aria-label={showPassword ? 'Hide Password' : 'Show Password'}
          aria-pressed={showPassword} onClick={() => {
            resumePasswordEditing.current = Boolean(document.querySelector('.osk-root--visible'));
            setShowPassword(!showPassword);
          }}>{showPassword ? <EyeOff/> : <Eye/>}</button>}
      </div>
    </div>;
  };

  return <main className="conversion-page" role="dialog" aria-modal="true" aria-labelledby="conversion-title"
    data-osk-layout="overlay" data-osk-persistent="true" data-osk-keep-controls="true">
    <header className="conversion-header">
      <div className="conversion-brand"><span><GitBranch aria-hidden="true"/></span><h1 id="conversion-title">Prod to Dev</h1></div>
      <ol className="conversion-steps" aria-label="Conversion Steps">
        {steps.map((label, index) => <li key={label} aria-current={step === index ? 'step' : undefined} data-finished={index < step}>
          <span>{index < step ? <Check aria-hidden="true"/> : index + 1}</span>{label}
        </li>)}
      </ol>
      <button className="conversion-button" disabled={busy || state?.running} onClick={() => state ? void perform('close') : onClose()}><X/>Close</button>
    </header>
    <section className="conversion-content">
      <div className="conversion-heading">
        <h2>{title}</h2>
        {state?.started && <span>Command {Math.min(state.index + 1, state.count)} of {state.count}</span>}
      </div>
      {error && <p className="conversion-error" role="alert">{error}</p>}
      {step === 0 && <div className="conversion-identity">
        <div className="conversion-intro">
          <CircleUserRound aria-hidden="true"/>
          <h3>Commit Author</h3>
          <p>Set the name and email Git will use for commits from this device.</p>
          <p className="conversion-key-note"><KeyRound aria-hidden="true"/>Existing SSH keys are kept. New keys have no passphrase.</p>
        </div>
        <div className="conversion-fields">
          {field('email', 'Email', email, setEmail, <Mail/>)}
          {field('author', 'GitHub Username / Author', name, setName, <CircleUserRound/>)}
        </div>
      </div>}
      {step === 1 && <div className="conversion-codes">
        <section className="conversion-scan">
          <QRCodeSVG title="Device SSH Public Key" value={state?.publicKey || ''} size={288} marginSize={4}/>
          <div><KeyRound aria-hidden="true"/><h3>Copy the Public Key</h3><p>Scan this code as text. Copy the entire public key on your phone.</p><small>The private key stays on this device.</small></div>
        </section>
        <section className="conversion-scan">
          <QRCodeSVG title="GitHub SSH Key Settings" value="https://github.com/settings/keys" size={224} marginSize={4}/>
          <div><Link2 aria-hidden="true"/><h3>Add It to GitHub</h3><p>Scan to open GitHub. Sign in, choose <b>New SSH Key</b> and select <b>Authentication</b>. Paste the key and save.</p></div>
        </section>
      </div>}
      {step === 2 && <div className="conversion-review">
        <div className="conversion-warning"><TriangleAlert aria-hidden="true"/><div><h3>Back Up Your Files</h3><p>Close VSCodium first. Keep the original card and an off-device backup.</p></div></div>
        <p className="conversion-path"><FolderGit2 aria-hidden="true"/>{state?.target}</p>
        <p>Artemis will clone the dev branch, build both UIs, then switch checkouts. The old folder stays on the card. You choose when to reboot.</p>
      </div>}
      {state?.started && <div className="conversion-output">
        <progress aria-label="Conversion Progress" value={state.index} max={state.count || 1}/>
        <h3><Terminal aria-hidden="true"/>Command Output</h3><pre>{state.tail.join('\n')}</pre>
        <small>{state.log}</small>{!state.running && <p role="status">{state.message}</p>}
      </div>}
      {authorize && field('sudo', 'Device Sudo Password (If Required)', password, setPassword, <LockKeyhole/>)}
    </section>
    <footer className="conversion-footer">
      {page > 0 && !state?.started && <button className="conversion-button" disabled={busy} onClick={() => { setPage(page - 1); setError(''); setPassword(''); setShowPassword(false); }}><ArrowLeft/>Back</button>}
      {state?.running ? <span role="status"><LoaderCircle className="houston-launch-spinner"/>Conversion Running</span>
        : <button className="conversion-button conversion-primary" disabled={!state || busy} onClick={advance}>
          {busy && <LoaderCircle className="houston-launch-spinner"/>}{nextLabel}{state?.failed ? <RotateCw/> : <ArrowRight/>}
        </button>}
    </footer>
    <button className="conversion-button conversion-done" data-osk-dismiss="true"><CheckCheck/>Done</button>
  </main>;
}
