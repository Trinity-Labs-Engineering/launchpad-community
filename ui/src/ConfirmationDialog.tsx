import { useEffect, useId, useRef, type ReactNode } from 'react';

export function ConfirmationDialog({ title, description, icon, children, confirmLabel, danger, busy, onCancel, onConfirm }: {
  title: string;
  description: string;
  icon: ReactNode;
  children?: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const titleId = useId();
  const descriptionId = useId();
  const dialog = useRef<HTMLFormElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const previous = document.activeElement;
    cancel.current?.focus({ preventScroll: true });
    return () => {
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);

  return (
    <div className="file-dialog-backdrop" role="presentation">
      <form ref={dialog} className="file-dialog power-dialog confirmation-dialog" role="alertdialog" aria-modal="true"
        aria-labelledby={titleId} aria-describedby={descriptionId}
        onSubmit={event => { event.preventDefault(); if (!busy) onConfirm(); }}
        onKeyDown={event => {
          if (event.key === 'Escape') { event.preventDefault(); onCancel(); }
          if (event.key !== 'Tab') return;
          const buttons = Array.from(dialog.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? []);
          const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
          event.preventDefault();
          buttons[(index + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length]?.focus();
        }}>
        <div className="power-dialog-heading">
          {icon}
          <div>
            <h2 id={titleId}>{title}</h2>
            <p id={descriptionId}>{description}</p>
          </div>
        </div>
        {children}
        <div className="file-dialog-actions">
          <button ref={cancel} type="button" className="action-button" onClick={onCancel}>Cancel</button>
          <button type="submit" className={danger ? 'action-button action-button--danger' : 'action-button action-button--primary'} disabled={busy}>
            {confirmLabel}
          </button>
        </div>
      </form>
    </div>
  );
}
