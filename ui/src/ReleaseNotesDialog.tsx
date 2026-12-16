import { useCallback, useLayoutEffect, useId, useRef, useState } from 'react';
import './releaseNotesDialog.css';

interface ReleasePage {
  title?: string;
  changes: string[];
  image?: {
    file: string;
    alt: string;
    highlight?: [number, number, number, number];
  };
}

export interface ReleaseNotes {
  title: string;
  houstonVersion?: string;
  launchpadVersion?: string;
  changes: string[];
  pages?: ReleasePage[];
}

const screenshots = import.meta.glob('../../../../release-note-images/*.{png,jpg,webp}', {
  eager: true,
  import: 'default',
  query: '?url',
}) as Record<string, string>;

const RELEASE_NOTES_FOOTSWITCH_EVENT = 'release-notes:footswitch';

function openReleaseDialog() {
  return document.querySelector('dialog[data-release-announcement][open]');
}

export function isReleaseNotesOpen() {
  return openReleaseDialog() !== null;
}

export function routeReleaseNotesFootswitch(switchId: number, pressed: boolean) {
  const surface = openReleaseDialog();
  if (!surface) return false;
  if (pressed && (switchId === 3 || switchId === 5)) {
    surface.dispatchEvent(new CustomEvent(RELEASE_NOTES_FOOTSWITCH_EVENT, {
      detail: switchId === 3 ? -1 : 1,
    }));
  }
  return true;
}

export function ReleaseNotesDialog({ release, onDone }: { release: ReleaseNotes; onDone: () => void }) {
  const title = release.title.replace(/^Artemis-OS /, 'Welcome to Artemis ');
  const pages: ReleasePage[] = release.pages?.length ? release.pages : release.changes.map(change => ({ changes: [change] }));
  const [index, setIndex] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const titleId = useId();
  const pageTitleId = useId();
  const swipe = useRef<{ id: number; x: number; y: number } | null>(null);
  const current = pages[index];
  const image = current.image;
  const screenshot = image && screenshots['../../../../release-note-images/' + image.file];

  const move = useCallback((direction: -1 | 1) => {
    setIndex(previous => Math.max(0, Math.min(previous + direction, pages.length - 1)));
  }, [pages.length]);

  useLayoutEffect(() => {
    const surface = dialog.current!;
    surface.showModal();
    heading.current?.focus({ preventScroll: true });
    const handleKey = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey || !/^[1-5]$|^Arrow(?:Left|Right)$/.test(event.key)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if (event.type !== 'keydown' || event.repeat) return;
      const direction = ['3', 'ArrowLeft'].includes(event.key) ? -1 : ['5', 'ArrowRight'].includes(event.key) ? 1 : 0;
      if (direction) move(direction);
    };
    const handleFootswitch = (event: Event) => move((event as CustomEvent<-1 | 1>).detail);
    surface.addEventListener(RELEASE_NOTES_FOOTSWITCH_EVENT, handleFootswitch);
    window.addEventListener('keydown', handleKey, true);
    window.addEventListener('keyup', handleKey, true);
    return () => {
      surface.removeEventListener(RELEASE_NOTES_FOOTSWITCH_EVENT, handleFootswitch);
      window.removeEventListener('keydown', handleKey, true);
      window.removeEventListener('keyup', handleKey, true);
      surface.close();
    };
  }, [move]);

  return (
    <dialog ref={dialog} className="release-notes-dialog" data-release-announcement="" aria-modal="true"
      aria-labelledby={titleId} onCancel={event => { event.preventDefault(); onDone(); }}>
      <header className="release-notes-header">
        <h2 ref={heading} id={titleId} tabIndex={-1}>{title}</h2>
        <p>{[release.houstonVersion && 'Houston ' + release.houstonVersion,
          release.launchpadVersion && 'Launchpad ' + release.launchpadVersion].filter(Boolean).join(' · ')}</p>
      </header>
      <section className="release-notes-page" data-illustrated={Boolean(screenshot)}
        aria-labelledby={current.title ? pageTitleId : undefined}
        onPointerDown={event => {
          if (event.pointerType !== 'touch') return;
          if (!event.isPrimary) { swipe.current = null; return; }
          swipe.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerCancel={() => { swipe.current = null; }}
        onPointerUp={event => {
          const start = swipe.current;
          if (!start || start.id !== event.pointerId) return;
          swipe.current = null;
          const dx = event.clientX - start.x;
          const dy = event.clientY - start.y;
          if (Math.abs(dx) >= 64 && Math.abs(dx) > Math.abs(dy) * 1.6) move(dx < 0 ? 1 : -1);
        }}>
        <div key={index} className="release-notes-copy" tabIndex={0}>
          {current.title && <h3 id={pageTitleId}>{current.title}</h3>}
          <ul aria-label="Release Changes">
            {current.changes.map((change, position) => <li key={position}>{change}</li>)}
          </ul>
        </div>
        {screenshot && image && <figure key={screenshot} className="release-notes-picture">
          <img src={screenshot} alt={image.alt} draggable={false} />
          {image.highlight && <span aria-hidden="true" style={{
            left: image.highlight[0] + '%', top: image.highlight[1] + '%',
            width: image.highlight[2] + '%', height: image.highlight[3] + '%',
          }} />}
        </figure>}
      </section>
      <footer className="release-notes-footer">
        {pages.length > 1 && <button type="button" className="release-notes-arrow release-notes-arrow--previous"
          aria-label="Previous Release Notes Page" disabled={index === 0} onClick={() => move(-1)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12 13 3v6h8v6h-8v6z" /></svg>
          <span>3</span>
        </button>}
        <div className="release-notes-position" aria-live="polite" aria-atomic="true">
          <span>Page {index + 1} of {pages.length}</span>
          <span className="release-notes-visually-hidden">{current.title}</span>
        </div>
        <button type="button" className="release-notes-done" onClick={onDone}>Done</button>
        {pages.length > 1 && <button type="button" className="release-notes-arrow release-notes-arrow--next"
          aria-label="Next Release Notes Page" disabled={index === pages.length - 1} onClick={() => move(1)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m21 12-10 9v-6H3V9h8V3z" /></svg>
          <span>5</span>
        </button>}
      </footer>
    </dialog>
  );
}
