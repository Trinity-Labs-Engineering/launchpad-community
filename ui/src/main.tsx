import React from 'react';
import ReactDOM from 'react-dom/client';
import { OnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { App } from './App';
import { claimOnScreenKeyboard } from './oskOwnership';
import './styles.css';

const ownsOnScreenKeyboard = claimOnScreenKeyboard(window);

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <>
      <App />
      {ownsOnScreenKeyboard ? <OnScreenKeyboard squareOverlay /> : null}
    </>
  </React.StrictMode>,
);
