import { translate } from '../../../i18n';
import { useState } from 'react';
import { useHorizontalSwipe } from './Carousel';
import { ChoiceStepper } from './ChoiceStepper';

const capabilities: Record<string, string[]> = {
  tone3000: ['Use neural amp and effects models', 'Explore guitar tones'],
  guitarix: ['Shape guitar tone with amp processing', 'Use guitar effects'],
  terminal: ['Run shell commands', 'Work with files and system tools'],
  'mixing-station': ['Control compatible digital mixers', 'Mix over a network'],
  'bosca-ceoil': ['Sketch musical ideas', 'Compose loops'],
  'tone-3000': ['Find neural amp models', 'Explore guitar tones'],
  'ultimate-guitar': ['Find guitar tabs', 'Browse chords and song references'],
  'trinity-labs': ['Explore the makers of Artemis', 'Learn about Artemis'],
  google: ['Search the web', 'Browse websites'],
  calculator: ['Perform calculations'],
  vnc: ['Share the Artemis screen', 'View it from TigerVNC'],
  steam: ['Open the Steam client', 'Access your Steam games'],
  btop: ['Monitor CPU and memory', 'View system temperatures'],
  pc: ['Stream your desktop PC', 'Use a paired controller'],
  ps: ['Stream your PS5', 'Use Remote Play on Artemis'],
  musescore4: ['Create and edit scores', 'Play and print sheet music'],
  retroarch: ['Run supported emulator cores', 'Use a controller or touchscreen'],
  files: ['Browse files', 'Move and delete files', 'Open text files'],
};

function SetupPages({ notes }: { notes: string[] }) {
  const [index, setIndex] = useState(0);
  const page = Math.min(index, notes.length - 1);
  const swipe = useHorizontalSwipe(direction => {
    setIndex(Math.max(0, Math.min(notes.length - 1, page + direction)));
  });

  return <section className="slide-setup" aria-label="Setup Instructions" data-no-swipe={notes.length > 1 || undefined}>
    <h3>Setup</h3>
    <div className="slide-setup-viewport" {...(notes.length > 1 ? swipe : {})}>
      <div className="slide-setup-track" style={{ transform: `translateX(-${page * 100}%)` }}>
        {notes.map((note, index) => (
          <ul className="slide-setup-page" key={index} inert={page !== index}>
            {note.split('\n').filter(line => line.trim()).map((line, bullet) => (
              <li key={bullet}>{translate(line.trim())}</li>
            ))}
          </ul>
        ))}
      </div>
    </div>
    {notes.length > 1 && <ChoiceStepper label="Setup Page" wrap={false}
      options={notes.map((_, index) => ({ value: String(index), label: `${index + 1} of ${notes.length}` }))}
      value={String(page)} onChange={value => setIndex(Number(value))} />}
  </section>;
}

export function SlideDetails({ id, description, setup = [] }: {
  id: string; description: string; setup?: string[];
}) {
  const items = capabilities[id] ?? (description ? [description] : ['Open this website']);
  return <>
    <div className="slide-description slide-details">
    <section aria-label="Capabilities">
      <ol className="slide-capabilities">{items.map((item, index) => <li key={item}>
        <span className="slide-capability-number" aria-hidden="true">{index + 1}:</span>
        <span>{translate(item)}</span>
      </li>)}</ol>
    </section>
    </div>
    {setup.length > 0 && <SetupPages notes={setup} />}
  </>;
}
