import { useEffect, useState, type ReactNode } from 'react';
import { useHorizontalSwipe } from './Carousel';

export function useWizardPreview(current: number, count: number, enabled: boolean, scope = '') {
  const [preview, setPreview] = useState<{ from: number; to: number; scope: string } | null>(null);
  const index = preview?.from === current && preview.scope === scope ? preview.to : current;
  useEffect(() => setPreview(null), [current, scope]);
  const swipe = useHorizontalSwipe(direction => {
    if (!enabled) return;
    const next = Math.max(0, Math.min(count - 1, index + direction));
    setPreview(next === current ? null : { from: current, to: next, scope });
  });
  const select = (next: number) => {
    if (enabled) setPreview(next === current ? null : { from: current, to: next, scope });
  };
  return { index, isPreview: index !== current, swipe, select };
}

export function WizardSteps({ labels, index, label, onSelect, disabled }: {
  labels: readonly string[];
  index: number;
  label: string;
  onSelect: (step: number) => void;
  disabled?: boolean;
}) {
  return (
    <ol className="transfer-steps" aria-label={label}>
      {labels.map((name, step) => (
        <li key={name}>
          <button type="button" aria-current={step === index ? 'step' : undefined} disabled={disabled} onClick={() => onSelect(step)}>
            <span>{step + 1}</span><span>{name}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}


export function WizardText({ text }: { text: string }) {
  return <>{text.split(/(enable\s+USB|Imports\s*(?:\/|→)\s*(?:NAM|IR|Samples)|Recordings|ARTEMIS)/gi).map((part, index) => {
    if (part === 'ARTEMIS') return <span key={index} className="wizard-artemis">{part}</span>;
    if (/^(enable\s+USB|Imports\s*(?:\/|→)\s*(?:NAM|IR|Samples)|Recordings)$/i.test(part)) return <span key={index} className="wizard-usb">{part}</span>;
    return part;
  })}</>;
}

export function WizardCard({ instruction, error, children, actions }: {
  instruction: string;
  error?: string;
  children?: ReactNode;
  actions: ReactNode;
}) {
  return (
    <section className="transfer-card wizard-card">
      <div className="wizard-content">
        <h2 className="wizard-instruction" aria-live="polite" data-error={Boolean(error)}>
          <WizardText text={error || instruction} />
        </h2>
        {children}
      </div>
      <div className="transfer-actions">{actions}</div>
    </section>
  );
}
