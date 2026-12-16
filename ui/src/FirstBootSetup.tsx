import { useEffect, useState, type ReactNode } from 'react';
import { DevicePasswordSetup } from './DevicePasswordSetup';
import setupLogo from './assets/TL_LOGO.png';
import { Check } from 'lucide-react';
import { initialiseLanguage, languages, saveLanguage, translate } from '../../../i18n';
import { ChoiceStepper } from './ChoiceStepper';
import { templates } from './LedCalibration';
import { fetchSshStatus, fetchLedCalibration, fetchNamMode, setNamMode, updateLedCalibration, type LedCalibration, type NamMode } from './api';

const modes = [
  { value: 'legacy', label: 'Legacy', description: 'Two full captures per loop.' },
  { value: 'single', label: 'Single', description: 'One full amp and up to two Lite pedals per loop.' },
  { value: 'lite', label: 'Lite', description: 'Up to two Lite amps and two Lite pedals per loop.' },
] as const;

export function FirstBootSetup({ wifi }: { wifi: (back: () => void, next: () => void) => ReactNode }) {
  const [step, setStep] = useState<'appearance' | 'wifi' | 'mode' | 'password' | 'finish'>('appearance');
  const [language, setLanguage] = useState(document.documentElement.lang || 'en');
  const [config, setConfig] = useState<LedCalibration>();
  const [template, setTemplate] = useState('standard');
  const [mode, setMode] = useState<NamMode>('legacy');
  const [initialMode, setInitialMode] = useState<NamMode>('legacy');
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setError('');
    Promise.all([fetchLedCalibration(), fetchNamMode()]).then(([led, nam]) => {
      if (!active) return;
      const match = templates.find(t => t.mode === led.paletteMode && t.palette.join() === led.palette.join());
      setTemplate(match?.value ?? (led.palette.join() === led.defaults.palette.join() ? 'standard' : 'current'));
      setConfig(led);
      setMode(nam.mode);
      setInitialMode(nam.mode);
    }).catch(reason => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [attempt]);

  const hasCustomPalette = config && config.palette.join() !== config.defaults.palette.join()
    && !templates.some(t => t.mode === config.paletteMode && t.palette.join() === config.palette.join());
  const selected = templates.find(t => t.value === template);
  const palette = selected?.palette ?? (template === 'current' ? config?.palette : config?.defaults.palette);
  async function advance() {
    if (!config || !palette || busy) return;
    setBusy(true);
    setError('');
    try {
      if (step === 'appearance') {
        const paletteMode = selected?.mode ?? (template === 'current' ? config.paletteMode : 'direct');
        if (paletteMode !== config.paletteMode || palette.join() !== config.palette.join()) {
          const next = { ...config, palette, paletteMode };
          await updateLedCalibration('save-palette', next);
          setConfig(next);
        }
        if (language !== document.documentElement.lang) {
          await saveLanguage(language);
          await initialiseLanguage();
        }
        setStep('wifi');
      } else {
        await setNamMode(mode);
        const status = await fetchSshStatus().catch(() => null);
        setStep(status?.ssh?.passwordConfigured === false ? 'password' : 'finish');
      }
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    window.parent.postMessage({ type: 'artemis-setup-ready' }, '*');
    const receive = (event: MessageEvent) => {
      if (event.source !== window.parent || event.data?.type !== 'artemis-setup-error') return;
      setError(event.data.message);
      setBusy(false);
    };
    window.addEventListener('message', receive);
    return () => window.removeEventListener('message', receive);
  }, []);
  function finish(destination: 'pedalboard' | 'system') {
    setBusy(true);
    setError('');
    window.parent.postMessage({ type: 'artemis-setup-finish', destination }, '*');
  }

  if (step === 'password') return <DevicePasswordSetup firstBoot onCancel={() => setStep('finish')} onSaved={() => setStep('finish')} />;
  if (step === 'wifi') return wifi(() => setStep('appearance'), () => setStep('mode'));
  return <main className="first-boot">
    <section className="first-boot-panel">
      <img className="setup-logo" src={setupLogo} alt="" />
      <h1>{step === 'appearance' ? 'Language and LED Colours' : step === 'mode' ? 'NAM Mode' : 'Setup Complete'}</h1>
      {step === 'appearance' && <div className="setup-appearance"><section>
        <h2>Device Language</h2>
        <ChoiceStepper label="Device Language" value={language} disabled={busy} onChange={setLanguage}
          options={Object.entries(languages).map(([value, entry]) => ({ value, label: entry.name }))} />
        <p lang={language}>{languages[language]?.notice}</p>
      </section><section>
        <h2>LED Colour Template</h2>
        <ChoiceStepper label="LED Colour Template" value={template} onChange={setTemplate} disabled={!config || busy}
          options={[{ value: 'standard', label: 'Standard' }, ...templates.map(t => ({ ...t, label: translate(t.label) })),
            ...(hasCustomPalette ? [{ value: 'current', label: 'Current Colours' }] : [])]} />
        <div className="setup-swatches" aria-hidden="true">{palette?.map((color, i) => <i key={i} style={{ backgroundColor: color }} />)}</div>
      </section></div>}
      {step === 'mode' && <div className="setup-modes" role="group" aria-label="NAM Mode">{modes.map(option =>
        <button key={option.value} type="button" aria-pressed={mode === option.value} disabled={busy} onClick={() => setMode(option.value)}>
          <strong>{translate(option.label)} {mode === option.value && <Check aria-hidden="true" />}</strong>
          <span>{translate(option.description)}</span>
        </button>)}</div>}
      {step === 'finish' && <p>Open My Pedalboard to add pedals and assign loops, or open System in Launchpad for advanced options.</p>}
      {mode !== initialMode && (step === 'mode' || step === 'finish') && <p>Your new NAM mode takes effect the next time Houston starts.</p>}
      {error && <p role="alert">{error}</p>}
      <footer>
        {step !== 'appearance' && <button className="action-button" disabled={busy} onClick={() => { setError(''); setStep(step === 'mode' ? 'wifi' : 'mode'); }}>Back</button>}
        {step === 'finish' ? <>
          <button className="action-button" disabled={busy} onClick={() => finish('system')}>Advanced Options</button>
          <button className="action-button action-button--primary" disabled={busy} onClick={() => finish('pedalboard')}>Open My Pedalboard</button>
        </> : !config && error ? <button className="action-button" onClick={() => setAttempt(n => n + 1)}>Retry</button>
          : <button className="action-button action-button--primary" disabled={busy || !config} onClick={() => void advance()}>Continue</button>}
      </footer>
    </section>
  </main>;
}
