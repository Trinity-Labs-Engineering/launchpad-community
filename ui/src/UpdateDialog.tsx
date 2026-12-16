import { useEffect, useId, useRef, type ReactNode } from 'react';

export function UpdateDialog({ title, onSkip, priority = false, action, children }: {
  title: string;
  onSkip?: () => void;
  priority?: boolean;
  action?: ReactNode;
  children: ReactNode;
}) {
  const titleId = useId();
  const surface = useRef<HTMLElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    surface.current?.focus({ preventScroll: true });
    return () => {
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);

  return (
    <div className={`file-dialog-backdrop${priority ? ' update-progress-backdrop' : ''}`}>
      <section
        ref={surface}
        className="file-dialog update-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={event => {
          if (event.key === 'Escape') {
            event.preventDefault();
            onSkip?.();
          }
          if (event.key !== 'Tab') return;
          const controls = [...event.currentTarget.querySelectorAll<HTMLElement>('button:not(:disabled), [tabindex="0"]')];
          const index = controls.indexOf(document.activeElement as HTMLElement);
          if (!controls.length || index === -1 || (event.shiftKey ? index === 0 : index === controls.length - 1)) {
            event.preventDefault();
            controls[event.shiftKey ? controls.length - 1 : 0]?.focus();
          }
        }}
      >
        <h2 id={titleId}>{title}</h2>
        {children}
        {onSkip || action ? <div className="update-dialog-footer">
          {onSkip && <button type="button" className="action-button update-dialog-skip" onClick={onSkip}>Skip for Now</button>}
          {action}
        </div> : null}
      </section>
    </div>
  );
}

export function UpdateProgressBar({ progress, label }: { progress?: number; label: string }) {
  const value = progress === undefined ? undefined : Math.max(0, Math.min(100, Math.round(progress)));
  return (
    <div className="update-dialog-progress">
      <div
        className={`update-progress-track${value === undefined ? ' update-progress-track--indeterminate' : ''}`}
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
      >
        <span style={value === undefined ? undefined : { width: `${value}%` }} />
      </div>
      {value !== undefined ? <span aria-hidden="true">{value}%</span> : null}
    </div>
  );
}
