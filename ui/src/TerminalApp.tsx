import { useCallback, useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { Bug, Ellipsis, Keyboard, PanelTopClose, PanelTopOpen, X } from 'lucide-react';
import { subscribeFootswitchEvents } from './api';
import { terminalRequest } from './terminalApi';
import type { FootswitchRuntimeEvent } from './types';
import '@xterm/xterm/css/xterm.css';
import './terminal.css';

interface Output { data: string; next: number; exited: boolean; exitCode?: number | null }

const FOOTSWITCH_SEQUENCES = ['\x1b[25~', '\x1b[26~', '\x1b[28~', '\x1b[29~', '\x1b[31~'];

export function TerminalApp({ sessionId, onExit, packageTitle }: { sessionId: string; onExit: () => void; packageTitle?: string }) {
  const endpoint = packageTitle ? 'package-session' : 'terminal';
  const [packageExit, setPackageExit] = useState<number | null>(null);
  const sendRequest = useCallback(<T = { ok: boolean },>(action: string, body: object, signal?: AbortSignal) =>
    terminalRequest<T>(action, body, signal, endpoint), [endpoint]);
  const host = useRef<HTMLDivElement>(null);
  const terminal = useRef<Terminal | null>(null);
  const resizeTerminal = useRef<(rescaleFontSize?: boolean) => void>(() => {});
  const targetRows = useRef(20);

  const control = useRef(false);
  const alt = useRef(false);
  const send = useRef<(data: string) => void>(() => {});
  const [ctrl, setCtrl] = useState(false);
  const [altArmed, setAltArmed] = useState(false);
  const [moreKeys, setMoreKeys] = useState(false);
  const [controlsOpen, setControlsOpen] = useState(Boolean(packageTitle));
  const [debugDialog, setDebugDialog] = useState(false);
  const [debugBusy, setDebugBusy] = useState(false);
  const [debugError, setDebugError] = useState('');

  const [error, setError] = useState('');
  const [lines, setLines] = useState(20);
  const [actualLines, setActualLines] = useState(0);
  const [touchActive, setTouchActive] = useState(false);
  const [keyboardRequested, setKeyboardRequested] = useState(false);

  useEffect(() => {
    let timer = 0;
    const pointers = new Set<number>();
    setTouchActive(false);
    const touched = (event: PointerEvent) => {
      if (event.type === 'pointermove' && !event.buttons) return;
      if (!(event.target instanceof Element)
        || !event.target.closest('.terminal-app, .osk-root')) return;
      if (event.type === 'pointerdown') pointers.add(event.pointerId);
      if (event.type === 'pointerup' || event.type === 'pointercancel') pointers.delete(event.pointerId);
      setTouchActive(true);
      window.clearTimeout(timer);
      if (pointers.size) return;
      timer = window.setTimeout(() => {
        setTouchActive(false);
        setControlsOpen(false);
        setMoreKeys(false);
        setKeyboardRequested(false);
        dismissOnScreenKeyboard();
      }, 3000);
    };
    // Keyboard and footswitch input deliberately do not reveal the chrome.
    // Observe the shared keyboard too, since it lives outside this dialog.
    const events = ['pointerdown', 'pointermove', 'pointerup', 'pointercancel'] as const;
    for (const event of events) document.addEventListener(event, touched, true);
    return () => {
      window.clearTimeout(timer);
      for (const event of events) document.removeEventListener(event, touched, true);
    };
  }, [sessionId]);

  useEffect(() => {
    // Dismissing the OSK blurs its target. Restore hardware-keyboard focus
    // after the idle attribute has disabled automatic touch-keyboard opening.
    if (!touchActive && !debugDialog) terminal.current?.focus();
  }, [touchActive, debugDialog]);

  useEffect(() => {
    if (!keyboardRequested) return;
    const frame = requestAnimationFrame(() => {
      terminal.current?.blur();
      terminal.current?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [keyboardRequested]);

  const typeCharacter = useCallback((character: string) => {
    let data = character;
    if (control.current) {
      const code = character.toUpperCase().charCodeAt(0);
      data = character === ' ' ? '\x00' : character === '?' ? '\x7f'
        : code >= 64 && code <= 95 ? String.fromCharCode(code - 64) : character;
      control.current = false;
      setCtrl(false);
    }
    if (alt.current) {
      data = '\x1b' + data;
      alt.current = false;
      setAltArmed(false);
    }
    terminal.current?.input(data);
  }, []);

  useEffect(() => {
    if (!keyboardRequested) return;
    const keyboard = document.querySelector('.osk-root');
    if (!keyboard) return;
    const observer = new MutationObserver(() => {
      if (!keyboard.classList.contains('osk-root--visible')) setKeyboardRequested(false);
    });
    observer.observe(keyboard, { attributes: true, attributeFilter: ['class'] });
    return () => observer.disconnect();
  }, [keyboardRequested]);

  useEffect(() => {
    if (!host.current) return;
    // Keep hardware typing ready. Opening the shared keyboard is explicit.
    const term = new Terminal({
      fontSize: 28, fontFamily: '"DejaVu Sans Mono", monospace',
      cursorBlink: true, scrollback: 5000, allowProposedApi: false,
      theme: { background: '#121212', foreground: '#edf3f7', cursor: '#68e0a5' },
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(host.current);
    terminal.current = term;
    requestAnimationFrame(() => term.focus());
    const textarea = term.textarea!;
    textarea.setAttribute('autocapitalize', 'off');
    textarea.setAttribute('autocomplete', 'off');
    textarea.setAttribute('autocorrect', 'off');
    textarea.setAttribute('aria-label', 'Terminal input');
    let disposed = false;
    let failed = false;
    let inputChain = Promise.resolve();
    const abort = new AbortController();
    const fail = (reason: unknown) => {
      if (disposed) return;
      failed = true;
      setError(reason instanceof Error ? reason.message : 'Terminal connection failed.');
    };
    send.current = (data: string) => {
      inputChain = inputChain.then(async () => {
        if (!disposed && !failed) await sendRequest('input', { sessionId, data });
      }).catch(fail);
    };
    const dataListener = term.onData(data => send.current(data));
    // The main Launchpad view intentionally suppresses its own navigation
    // while this modal terminal is open.  Send press edges straight to the
    // PTY instead. F13-F17 escape sequences keep physical switch actions
    // distinct from keyboard digits, which retain direct-number selection.
    const unsubscribeFootswitch = subscribeFootswitchEvents(
      (event: FootswitchRuntimeEvent) => {
        if (disposed || !event.pressed) return;
        const switchId = Number(event.switchId ?? event.switch);
        if (Number.isInteger(switchId) && switchId >= 1 && switchId <= 5) {
          term.input(FOOTSWITCH_SEQUENCES[switchId - 1]);
        }
      },
    );
    // The shared OSK emits synthetic key lifecycles. xterm handles special
    // keys, but normal characters normally rely on trusted browser input.
    // Capture synthetic keys once and cancel the OSK's textarea fallback.
    const syntheticKey = (event: KeyboardEvent) => {
      if (event.isTrusted) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if (event.type !== 'keydown') return;
      if (event.key.length === 1) {
        typeCharacter(event.key);
      } else {
        const cursorPrefix = term.modes.applicationCursorKeysMode ? '\x1bO' : '\x1b[';
        const keys: Record<string, string> = { Enter: '\r', Backspace: '\x7f',
          ArrowUp: `${cursorPrefix}A`, ArrowDown: `${cursorPrefix}B`,
          ArrowRight: `${cursorPrefix}C`, ArrowLeft: `${cursorPrefix}D` };
        if (keys[event.key]) term.input(keys[event.key]);
      }
    };
    for (const type of ['keydown', 'keypress', 'keyup']) textarea.addEventListener(type, syntheticKey as EventListener, true);
    let fitFrame = 0;
    let initialFontFitComplete = false;
    let scalingFont = false;
    const resize = (rescaleFontSize = false) => {
      // Setting xterm's font changes its canvas dimensions and can itself
      // notify ResizeObserver. Do not let that observer cancel a requested
      // initial/slider font search midway through.
      if (scalingFont && !rescaleFontSize) return;
      cancelAnimationFrame(fitFrame);
      if (disposed || !host.current?.clientHeight || !host.current.clientWidth) return;
      const resizeAtCurrentFontSize = () => {
        fitFrame = requestAnimationFrame(() => {
          if (disposed) return;
          const applyDimensions = () => {
            if (disposed) return;
            const dimensions = fit.proposeDimensions();
            if (!dimensions) return;
            const cols = Math.min(500, dimensions.cols);
            const rows = Math.min(200, dimensions.rows);
            term.resize(cols, rows);
            setActualLines(term.rows);
            scalingFont = false;
          };
          applyDimensions();
        });
      };
      // Layout changes, including opening the toolbar, only
      // change the grid. Re-running the font search on each ResizeObserver
      // notification briefly cycles every candidate size and makes the whole
      // terminal appear to resize. Font scaling is therefore opt-in.
      if (!rescaleFontSize && initialFontFitComplete) {
        resizeAtCurrentFontSize();
        return;
      }
      // xterm updates its rendered cell metrics on the next animation frame.
      // Measure each candidate after that update, then fit once at the end.
      scalingFont = true;
      let low = 2, high = 40, best = 2;
      const measure = () => {
        if (disposed) return;
        if (low > high) {
          term.options.fontSize = best;
          initialFontFitComplete = true;
          resizeAtCurrentFontSize();
          return;
        }
        const size = Math.floor((low + high) / 2);
        term.options.fontSize = size;
        fitFrame = requestAnimationFrame(() => {
          if (disposed) return;
          const dimensions = fit.proposeDimensions();
          if (!dimensions) return;
          if (dimensions.rows >= targetRows.current) { best = size; low = size + 1; }
          else high = size - 1;
          measure();
        });
      };
      measure();
    };
    resizeTerminal.current = resize;
    // Serialize resizes so an older HTTP request cannot overwrite the last size.
    let resizeChain = Promise.resolve();
    const resized = term.onResize(({ cols, rows }) => {
      resizeChain = resizeChain.then(async () => {
        if (!disposed && !failed) await sendRequest('resize', { sessionId, cols, rows });
      }).catch(fail);
    });
    const observer = new ResizeObserver(() => resize());
    observer.observe(host.current);
    // Find the initial readable font once. Subsequent layout changes retain
    // it and only adjust rows/columns.
    const frame = requestAnimationFrame(() => resize(true));
    // Let StrictMode finish its effect replay before consuming any output.
    const pollTimer = window.setTimeout(() => {
      void (async () => {
        let after = 0;
        while (!disposed && !failed) {
          const output = await sendRequest<Output>('poll', { sessionId, after }, abort.signal);
          if (disposed) return;
          const bytes = Uint8Array.from(atob(output.data), char => char.charCodeAt(0));
          // Await xterm parsing: output is acknowledged only once rendered.
          if (bytes.length) await new Promise<void>(resolve => term.write(bytes, resolve));
          after = output.next;
          if (output.exited) {
            failed = true;
            dismissOnScreenKeyboard();
            if (packageTitle) {
              setPackageExit(output.exitCode ?? 1);
              setControlsOpen(true);
            } else {
              onExit();
            }
            return;
          }
        }
      })().catch(fail);
    }, 0);
    const closeOnUnload = () => {
      void fetch(`/api/${endpoint}/close`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sessionId }), keepalive: true,
      }).catch(() => {});
    };
    window.addEventListener('pagehide', closeOnUnload);
    return () => {
      disposed = true;
      abort.abort();
      window.clearTimeout(pollTimer);
      cancelAnimationFrame(frame);
      cancelAnimationFrame(fitFrame);
      window.removeEventListener('pagehide', closeOnUnload);
      observer.disconnect();
      resized.dispose();
      dataListener.dispose();
      unsubscribeFootswitch();
      for (const type of ['keydown', 'keypress', 'keyup']) textarea.removeEventListener(type, syntheticKey as EventListener, true);
      term.dispose();
      terminal.current = null;
      resizeTerminal.current = () => {};
    };
  }, [sessionId, onExit, typeCharacter, endpoint, packageTitle, sendRequest]);

  const key = (value: string) => { terminal.current?.input(value); terminal.current?.focus(); };
  const arrow = (suffix: string) => key(`${terminal.current?.modes.applicationCursorKeysMode ? '\x1bO' : '\x1b['}${suffix}`);
  const toggleKeyboard = () => {
    setKeyboardRequested(!keyboardRequested);
    if (keyboardRequested) {
      dismissOnScreenKeyboard();
      requestAnimationFrame(() => terminal.current?.focus());
    }
  };
  const close = async () => {
    try {
      await sendRequest('close', { sessionId });
    } finally {
      // The server's lease also cleans up a shell if the connection is lost.
      dismissOnScreenKeyboard();
      onExit();
    }
  };

  const openDebugDialog = () => {
    dismissOnScreenKeyboard();
    setDebugError('');
    setDebugDialog(true);
  };

  const closeDebugDialog = () => {
    if (debugBusy) return;
    setDebugDialog(false);
    setDebugError('');
    requestAnimationFrame(() => terminal.current?.focus());
  };

  const startDebugMode = async () => {
    if (debugBusy) return;
    setDebugBusy(true);
    setDebugError('');
    try {
      await sendRequest('debug-mode', { sessionId });
      // The server now exits non-zero so the Wayland supervisor can replace
      // this React kiosk with the one-shot native recovery terminal.
    } catch (caught) {
      setDebugBusy(false);
      setDebugError(caught instanceof Error ? caught.message : 'Unable to open native debug mode.');
    }
  };


  return (
    <section className={`terminal-app${touchActive ? '' : ' terminal-app--touch-idle'}`} role="dialog" aria-modal="true" aria-label={packageTitle ?? 'Terminal'}
      data-osk-persistent="true" data-osk-keep-controls="true" data-osk-layout="overlay"
      data-osk-auto-open={keyboardRequested ? undefined : 'false'}>
      {!controlsOpen && <button type="button" className="nav-button terminal-controls-toggle" onClick={() => {
        setControlsOpen(true);
        terminal.current?.focus();
      }}
        aria-label="Show Terminal Controls" aria-expanded="false" title="Show Terminal Controls"><PanelTopOpen aria-hidden="true" /></button>}
      {controlsOpen && <div className="terminal-controls" onMouseDown={event => {
        if ((event.target as Element).closest('button')) event.preventDefault();
      }}>
        <header className="top-nav terminal-toolbar">
          <nav className="top-nav-groups" aria-label="Terminal shortcuts">
            <button type="button" className="nav-button terminal-interrupt" data-tone="red" title="Interrupt (Ctrl+C)" onClick={() => key('\x03')}>Ctrl+C</button>
            <button type="button" className="nav-button" aria-pressed={ctrl} onClick={() => {
              control.current = !control.current;
              setCtrl(control.current);
              terminal.current?.focus();
            }}>Ctrl</button>
            <button type="button" className="nav-button" onClick={() => key('\t')}>Tab</button>
            <button type="button" className="nav-button" onClick={() => key('\x1b')}>Esc</button>
            <button type="button" className="nav-button" onClick={() => key('\r')}>Enter</button>
            <button type="button" className="nav-button" aria-label="Delete Forward" title="Delete Forward" onClick={() => key('\x1b[3~]')}>Del</button>
          </nav>
          <div className="terminal-toolbar-heading">
            <strong className="top-nav-title">{packageTitle ?? 'Terminal'}</strong>
            {packageExit !== null && <span role="status">{packageExit === 0 ? 'Completed' : `Exited with status ${packageExit}`}</span>}
            <label className="terminal-zoom">
              <span>Lines: {actualLines || lines}</span>
              <input type="range" min="12" max="32" value={lines} aria-label="Terminal lines"
                aria-valuetext={`${lines} target lines, ${actualLines || lines} displayed`}
                onChange={event => {
                  const value = Number(event.currentTarget.value);
                  targetRows.current = value;
                  setLines(value);
                  // Changing the zoom is an explicit request to rescale text.
                  resizeTerminal.current(true);
                }} />
            </label>
          </div>
          <nav className="top-nav-actions" aria-label="Terminal controls">
            {!packageTitle && <button type="button" className="nav-button" data-tone="yellow" onClick={openDebugDialog}><Bug aria-hidden="true" /><span>Debug Mode</span></button>}
            <button type="button" className="nav-button" data-tone="green" aria-pressed={keyboardRequested} onClick={toggleKeyboard}><Keyboard aria-hidden="true" /><span>Keyboard</span></button>
            <button type="button" className="nav-button" data-tone="blue" aria-expanded={moreKeys} aria-controls="terminal-extra-keys" onClick={() => setMoreKeys(value => !value)}><Ellipsis aria-hidden="true" /><span>More</span></button>
            <button type="button" className="nav-button" aria-label="Hide terminal controls" onClick={() => {
              setMoreKeys(false);
              setControlsOpen(false);
              terminal.current?.focus();
            }}><PanelTopClose aria-hidden="true" /><span>Hide</span></button>
            <button type="button" className="nav-button" data-tone="red" aria-label="Close terminal" onClick={() => void close().catch(() => {})}><X aria-hidden="true" /><span>Close</span></button>
          </nav>
        </header>
        {moreKeys && <div id="terminal-extra-keys" className="terminal-extra-keys" role="group" aria-label="Extra terminal keys">
          <button type="button" className="nav-button" aria-pressed={altArmed} onClick={() => {
            alt.current = !alt.current;
            setAltArmed(alt.current);
            terminal.current?.focus();
          }}>Alt</button>
          <button type="button" className="nav-button" aria-label="Type backtick" onClick={() => { typeCharacter('`'); terminal.current?.focus(); }}>`</button>
          <button type="button" className="nav-button" onClick={() => arrow('H')}>Home</button>
          <button type="button" className="nav-button" onClick={() => arrow('F')}>End</button>
          <button type="button" className="nav-button" onClick={() => key('\x1b[5~')}>PgUp</button>
          <button type="button" className="nav-button" onClick={() => key('\x1b[6~')}>PgDn</button>
          <button type="button" className="nav-button" onClick={() => key('\x1b[2~')}>Ins</button>
          {['\x1bOP', '\x1bOQ', '\x1bOR', '\x1bOS', '\x1b[15~', '\x1b[17~', '\x1b[18~', '\x1b[19~', '\x1b[20~', '\x1b[21~', '\x1b[23~', '\x1b[24~'].map((sequence, index) =>
            <button type="button" className="nav-button" key={sequence} onClick={() => key(sequence)}>F{index + 1}</button>)}
        </div>}
      </div>}
      {debugDialog && <div className="terminal-debug-backdrop" role="presentation">
        <section className="file-dialog confirmation-dialog terminal-debug-dialog" role="alertdialog" aria-modal="true"
          aria-labelledby="terminal-debug-title" aria-describedby="terminal-debug-description"
          tabIndex={-1} onKeyDown={event => { if (event.key === 'Escape') closeDebugDialog(); }}>
          <h2 id="terminal-debug-title">Open Native Debug Mode?</h2>
          <p id="terminal-debug-description">
            This closes the React kiosk and opens the independent recovery terminal with its system-level keyboard.
            Exiting that terminal returns to the normal kiosk.
          </p>
          {debugError && <p className="terminal-debug-error" role="alert">{debugError}</p>}
          <div className="file-dialog-actions">
            <button className="action-button" autoFocus disabled={debugBusy} onClick={closeDebugDialog}>Cancel</button>
            <button className="action-button action-button--primary" disabled={debugBusy} onClick={() => void startDebugMode()}>
              {debugBusy ? 'Opening…' : 'Open Debug Mode'}
            </button>
          </div>
        </section>
      </div>}
      {error && <div className="terminal-error" role="alert">{error}</div>}
      <div className="terminal-screen" ref={host} />
    </section>
  );
}
