import { Activity, Calculator, FileText, Gamepad2, Globe2, Guitar, Monitor, Music2, Package, Radio, Rocket, ScreenShare, SlidersHorizontal } from 'lucide-react';

const icons = {
  shuttle: [Rocket, '#429c99'],
  guitarix: [Guitar, '#ff9f1c'],
  google: [Globe2, '#4285f4'],
  calculator: [Calculator, '#f7c948'],
  vnc: [ScreenShare, '#48c9b0'],
  steam: [Gamepad2, '#75a9f9'],
  btop: [Activity, '#ef5973'],
  pc: [Monitor, '#a88af5'],
  ps: [Gamepad2, '#5989f1'],
  musescore4: [Music2, '#52b8ed'],
  'mixing-station': [SlidersHorizontal, '#ed7a50'],
  retroarch: [Radio, '#e77fc1'],
  files: [FileText, '#8dcf62'],
} as const;

export function SlideIcon({ id }: { id: string }) {
  const [Icon, color] = icons[id as keyof typeof icons] ?? [Package, '#8b9caf'];
  return <div className="icon-badge slide-square-icon" style={{ backgroundColor: color }} aria-hidden="true"><Icon /></div>;
}
