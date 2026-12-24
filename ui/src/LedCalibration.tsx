import { translate } from '../../../i18n';
import { ChoiceStepper } from './ChoiceStepper';
import { useContext, useEffect, useRef, useState, type CSSProperties } from 'react';
import { ArrowLeft, Check, FolderOpen, RotateCcw, SlidersHorizontal } from 'lucide-react';
import { fetchLedCalibration, updateLedCalibration, type LedCalibration, type LedProfile, type LedWhiteBalance } from './api';
import { FileLibraryTitleContext, LibraryAction } from './FileLibrary';
import { usePageBack } from './PageBack';

const channelNames = ['red', 'green', 'blue'] as const;
const factoryNames = ['Red', 'Orange', 'Green', 'Blue', 'Purple'];
export const templates: { value: string; label: string; palette: string[]; mode: LedProfile['paletteMode'] }[] = [
  { value: 'white', label: 'All White', mode: 'direct', palette: Array(5).fill('#FFFFFF') },
  { value: 'protanopia', label: 'Protanopia', mode: 'accessible', palette: ['#17365D', '#0072B2', '#56B4E9', '#E69F00', '#FFF2AA'] },
  { value: 'deuteranopia', label: 'Deuteranopia', mode: 'accessible', palette: ['#332288', '#4488BB', '#88CCEE', '#CC8800', '#FFFFBB'] },
  { value: 'tritanopia', label: 'Tritanopia', mode: 'accessible', palette: ['#542032', '#B33B50', '#F7A6A6', '#007D79', '#AEF3E7'] },
  { value: 'greyscale', label: 'Greyscale', mode: 'greyscale', palette: ['#FFFFFF', '#BFBFBF', '#808080', '#404040', '#000000'] },
];

type Pane = 'colour' | 'mix' | 'balance' | 'profiles';

// A quick return to this page must wait for the last page's restore.
let hardware = Promise.resolve();
function enqueue(operation: () => Promise<unknown>) {
  const result = hardware.then(operation);
  hardware = result.then(() => undefined, () => undefined);
  return result;
}

function rgb(hex: string): LedWhiteBalance {
  const byte = (offset: number) => parseInt(hex.slice(offset, offset + 2), 16);
  return { red: byte(1), green: byte(3), blue: byte(5) };
}

export function LedCalibrationPage({ onClose }: { onClose: (saved: boolean) => void }) {
  const setTitle = useContext(FileLibraryTitleContext);
  useEffect(() => {
    setTitle('LED Calibration');
    return () => setTitle('');
  }, [setTitle]);
  const [saved, setSaved] = useState<LedCalibration>();
  const [draft, setDraft] = useState<LedProfile>();
  const [name, setName] = useState('');
  const [profileKey, setProfileKey] = useState('standard');
  const [slot, setSlot] = useState(0);
  const [pane, setPane] = useState<Pane>('colour');
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [preview, setPreview] = useState(translate('Loading…'));
  const finished = useRef(false);
  const touched = useRef(false);
  const exiting = useRef(false);
  const [restoreFailed, setRestoreFailed] = useState(false);
  useEffect(() => {
    let active = true;
    void hardware.then(fetchLedCalibration).then(config => {
      if (!active) return;
      setSaved(config);
      setDraft({ paletteMode: config.paletteMode, palette: config.palette, colors: config.colors, whiteBalance: config.whiteBalance });
      setName(config.activeProfile || '');
      setError('');
    }).catch(reason => { if (active) setError(String(reason)); });
    return () => {
      active = false;
      if (!finished.current && touched.current) void enqueue(() => updateLedCalibration('cancel')).catch(() => {});
    };
  }, [loadAttempt]);

  const pattern = pane === 'balance' ? 'white' : 'palette';
  const previewSlot = pane === 'colour' || pane === 'mix' ? slot : null;
  useEffect(() => {
    if (!draft) return;
    let active = true;
    setPreview('Updating LEDs…');
    const timer = window.setTimeout(() => {
      void enqueue(async () => {
        if (!active || exiting.current) return;
        touched.current = true;
        const profile = previewSlot === null ? draft : {
          ...draft,
          paletteMode: 'direct' as const,
          palette: draft.palette.map((color, index) => index === previewSlot
            ? (draft.paletteMode === 'greyscale' ? '#FFFFFF' : color) : '#000000'),
        };
        await updateLedCalibration('preview', profile, pattern);
        if (active) { setPreview('Live preview'); setError(''); }
      }).catch(reason => { if (active) setError(String(reason)); });
    }, 120);
    return () => { active = false; window.clearTimeout(timer); };
  }, [draft, pattern, previewSlot, retry]);

  async function finish(save: boolean) {
    if (exiting.current) return;
    exiting.current = true;
    setWorking(true);
    try {
      if (save || touched.current) await enqueue(() => updateLedCalibration(save ? 'save' : 'cancel', draft, 'palette', name.trim()));
      finished.current = true;
      onClose(save);
    } catch (reason) {
      setError(String(reason));
      setRestoreFailed(!save);
      exiting.current = false;
      setWorking(false);
    }
  }
  usePageBack(true, () => { void finish(false); });

  const hex = draft?.palette[slot] ?? '#FFFFFF';
  const mix = draft?.colors[hex];
  const channels = pane === 'balance' ? draft?.whiteBalance : pane === 'mix' ? mix : rgb(hex);
  function change(channel: keyof LedWhiteBalance, value: number) {
    if (!draft || !channels) return;
    const next = { ...channels, [channel]: Math.min(255, Math.max(0, value)) };
    if (pane === 'balance') setDraft({ ...draft, whiteBalance: next });
    else if (pane === 'mix') setDraft({ ...draft, colors: { ...draft.colors, [hex]: next } });
    else {
      const color = '#' + channelNames.map(key => next[key].toString(16).padStart(2, '0')).join('').toUpperCase();
      setDraft({ ...draft, paletteMode: 'direct', palette: draft.palette.map((entry, index) => index === slot ? color : entry) });
    }
  }
  function reset() {
    if (!draft || !saved) return;
    if (pane === 'balance') setDraft({ ...draft, whiteBalance: saved.defaults.whiteBalance });
    else if (pane === 'mix') setDraft({ ...draft, colors: { ...draft.colors, [hex]: saved.defaults.colors[hex] } });
    else setDraft({ ...draft, paletteMode: 'direct', palette: draft.palette.map((entry, index) => index === slot ? saved.defaults.palette[index] : entry) });
  }
  function load(key: string) {
    if (!saved || !draft) return;
    if (key.startsWith('user:')) {
      const profileName = key.slice(5);
      setDraft(saved.profiles[profileName]);
      setName(profileName);
    } else {
      const template = templates.find(item => item.value === key);
      setDraft({ ...draft, paletteMode: template?.mode ?? 'direct', palette: template?.palette ?? saved.defaults.palette });
      setName('');
    }
  }

  return <main className="page page--power led-page" data-osk-persistent="true" data-osk-keep-controls="true" aria-label="LED Calibration">
    <div className="led-board">
      {draft?.palette.map((color, index) => {
        const factory = saved?.defaults.palette.indexOf(color) ?? -1;
        const label = factory >= 0 ? translate(factoryNames[factory]) : color === '#FFFFFF' ? translate('White') : color;
        const { red, green, blue } = rgb(color);
        const linear = (channel: number) => channel / 255 <= 0.03928 ? channel / 255 / 12.92 : ((channel / 255 + 0.055) / 1.055) ** 2.4;
        const luminance = 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);
        const textColor = (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) ? '#000' : '#fff';
        return <button key={index} className="led-slot" data-osk-dismiss="true" style={{ '--slot-color': color, '--slot-text-color': textColor } as CSSProperties}
          aria-label={`LED ${index + 1}, ${label}`} aria-pressed={slot === index && (pane === 'colour' || pane === 'mix')}
          disabled={working} onClick={() => { setSlot(index); setPane('colour'); }}>
          <strong>{label}</strong><span>LED {index + 1}</span>
        </button>;
      })}
      <section className="led-editor" aria-label="LED settings">
        <header><h2>{pane === 'profiles' ? 'Configurations' : pane === 'balance' ? 'White Balance' : `LED ${slot + 1} · ${pane === 'mix' ? translate('Hardware Mix') : translate('Preset Colour')}`}</h2>
          <small role="status">{working ? 'Working…' : error ? '' : preview}</small></header>
        {error && <p role="alert">{error} <button disabled={working} onClick={() => saved ? setRetry(retry + 1) : setLoadAttempt(loadAttempt + 1)}>Retry</button></p>}
        {draft && saved && (pane === 'profiles' ? <div className="led-profiles">
          <div className="led-profile-loader">
            <ChoiceStepper label="Configuration to Load" value={profileKey} onChange={setProfileKey} disabled={working}
              options={[{ value: 'standard', label: 'Standard' }, ...templates,
                ...Object.keys(saved.profiles).sort().map(label => ({ value: 'user:' + label, label: 'Saved · ' + label }))]} />
            <button disabled={working} onClick={() => load(profileKey)}><FolderOpen aria-hidden="true" /> Load Colours</button>
          </div>
          <label>Save As<input value={name} maxLength={48} disabled={working} placeholder="Configuration name (optional)" onChange={event => setName(event.target.value)} /></label>
          <small>{name.trim() && Object.keys(saved.profiles).includes(name.trim()) ? 'Saving updates this configuration and the device default.' : 'Save to use these colours in Launchpad and Houston. Add a name to load it again.'}</small>
        </div> : <>
          {channels && <div className="led-channels">{channelNames.map(channel => <div className="led-channel" key={channel} data-channel={channel}>
            <label htmlFor={'led-' + channel}>{translate(channel)}</label>
            <button aria-label={'Decrease ' + channel} disabled={working || channels[channel] === 0} onClick={() => change(channel, channels[channel] - 1)}>−</button>
            <input id={'led-' + channel} type="range" min="0" max="255" value={channels[channel]} disabled={working} onChange={event => change(channel, Number(event.target.value))} />
            <button aria-label={'Increase ' + channel} disabled={working || channels[channel] === 255} onClick={() => change(channel, channels[channel] + 1)}>+</button>
            <output>{channels[channel]}</output>
          </div>)}</div>}
          {pane === 'balance' ? <small>All five LEDs preview white while you adjust the balance.</small> : mix &&
            <button className="led-mix-toggle" disabled={working} onClick={() => setPane(pane === 'mix' ? 'colour' : 'mix')}>{pane === 'mix' ? 'Edit Preset Colour' : 'Calibrate Hardware Mix'}</button>}
        </>)}
      </section>
    </div>
    <nav className="secondary-nav library-actions" data-osk-dismiss="true" aria-label="LED calibration actions">
      <LibraryAction icon={<ArrowLeft />} disabled={working} onClick={() => restoreFailed ? onClose(false) : void finish(false)}>{restoreFailed ? 'Leave Preview' : 'Cancel'}</LibraryAction>
      <LibraryAction icon={<FolderOpen />} disabled={working || !draft} aria-pressed={pane === 'profiles'} onClick={() => setPane('profiles')}>Configurations</LibraryAction>
      <LibraryAction icon={<SlidersHorizontal />} disabled={working || !draft} aria-pressed={pane === 'balance'} onClick={() => setPane('balance')}>White Balance</LibraryAction>
      <LibraryAction icon={<RotateCcw />} disabled={working || !draft || pane === 'profiles'} onClick={reset}>Reset {pane === 'balance' ? 'Balance' : pane === 'mix' ? 'Mix' : 'Slot'}</LibraryAction>
      <LibraryAction className="secondary-nav-button--primary" icon={<Check />} disabled={working || !draft} onClick={() => void finish(true)}>Save &amp; Apply</LibraryAction>
    </nav>
  </main>;
}
