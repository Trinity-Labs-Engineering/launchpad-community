import { useEffect, useRef, useState } from 'react';
import { Check, Languages } from 'lucide-react';
import { languages, saveLanguage } from '../../../i18n';
import { usePageBack } from './PageBack';

export function LanguageDialog({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [selected, setSelected] = useState(document.documentElement.lang || 'en');
  const preview = languages[selected] ?? languages.en;
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  usePageBack(true, () => { if (!saving) onClose(); });

  async function apply() {
    if (selected === document.documentElement.lang) return onClose();
    setSaving(true);
    try {
      await saveLanguage(selected);
      window.location.reload();
    } catch {
      setFailed(true);
      setSaving(false);
    }
  }
  return <dialog ref={dialog} className="file-dialog language-dialog" aria-labelledby="languages-title"
    onCancel={event => { event.preventDefault(); if (!saving) onClose(); }}>
    <header className="language-dialog-heading"><Languages aria-hidden="true" /><h2 id="languages-title">Languages</h2></header>
    <div className="language-grid" role="group" aria-labelledby="languages-title">
      {Object.entries(languages).map(([code, { name, flag }]) =>
        <button key={code} type="button" className="language-choice" lang={code} disabled={saving}
          aria-pressed={selected === code} onClick={() => { setSelected(code); setFailed(false); }}>
          <img src={new URL(`./assets/flags/${flag}.svg`, import.meta.url).href} alt="" />
          <span>{name}</span>
          {selected === code && <Check aria-hidden="true" />}
        </button>)}
    </div>
    <p className="language-notice" aria-live="polite" lang={selected}>{preview.notice}</p>
    {failed && <p role="alert">Unable to Save Language</p>}
    <footer className="language-actions">
      <button type="button" className="secondary-nav-button" disabled={saving} onClick={onClose}>Cancel</button>
      <button type="button" lang={selected} className="secondary-nav-button secondary-nav-button--primary"
        disabled={saving} onClick={() => void apply()}>{preview.apply}</button>
    </footer>
  </dialog>;
}
