import { Activity, Music } from 'lucide-react';

export const IrIcon = Activity;
export const RecordingIcon = Music;

export function NamIcon() {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M5 5 12 9 19 5M5 19l7-4 7 4M5 5v14M19 5v14M12 9v6" />
    <circle cx="5" cy="5" r="2" fill="currentColor" />
    <circle cx="19" cy="5" r="2" fill="currentColor" />
    <circle cx="12" cy="12" r="2" fill="currentColor" />
    <circle cx="5" cy="19" r="2" fill="currentColor" />
    <circle cx="19" cy="19" r="2" fill="currentColor" />
  </svg>;
}
