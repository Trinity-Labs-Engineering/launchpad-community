import ReactDOM from 'react-dom/client';
import { OnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { claimOnScreenKeyboard, isLaunchpadOrigin } from './oskOwnership';

function mountKeyboard() {
  // Launchpad owns its keyboard. Injecting the web-kiosk copy there gives two
  // components competing over focus and --osk-safe-area, which can strand a
  // keyboard-sized blank region after a dialog closes.
  if (isLaunchpadOrigin(window.location.origin) || !claimOnScreenKeyboard(window)) {
    return;
  }

  const host = document.createElement('div');
  host.id = 'launchpad-kiosk-keyboard';
  // Webkiosk forces a device scale factor of 1, so each frame's devicePixelRatio
  // reflects its rendered page zoom even before the toolbar receives a response.
  const syncKeyboardScale = () => {
    host.style.setProperty('--osk-page-scale', String(1 / window.devicePixelRatio));
  };
  syncKeyboardScale();
  window.addEventListener('resize', syncKeyboardScale);
  document.documentElement.appendChild(host);
  ReactDOM.createRoot(host).render(<OnScreenKeyboard squareOverlay />);
}

if (document.documentElement) {
  mountKeyboard();
} else {
  document.addEventListener('DOMContentLoaded', mountKeyboard, { once: true });
}
