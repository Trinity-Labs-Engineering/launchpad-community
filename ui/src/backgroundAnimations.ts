import type { RecoveryStatus } from './types';

/** Pause decoration without stopping the recovery UI's polling or heartbeat. */
export function trackBackgroundAnimations(onChange: (paused: boolean) => void) {
  let focused = document.hasFocus();
  let anotherRuntimeOwnsDisplay = false;
  let lastPaused: boolean | undefined;

  const publish = () => {
    const paused = document.visibilityState === 'hidden' || !focused || anotherRuntimeOwnsDisplay;
    if (paused !== lastPaused) {
      lastPaused = paused;
      onChange(paused);
    }
  };
  const focus = () => {
    focused = true;
    // Returning to this window should render immediately, before the next
    // watchdog poll observes the completed handoff back to Launchpad.
    anotherRuntimeOwnsDisplay = false;
    publish();
  };
  const blur = () => {
    focused = false;
    publish();
  };
  const visibility = () => {
    focused = document.hasFocus();
    if (document.visibilityState === 'visible' && focused) {
      anotherRuntimeOwnsDisplay = false;
    }
    publish();
  };

  window.addEventListener('focus', focus);
  window.addEventListener('blur', blur);
  document.addEventListener('visibilitychange', visibility);
  publish();

  return {
    updateRuntime(status: RecoveryStatus) {
      const watchdog = status.watchdog;
      // Wayland can leave a covered kiosk document "visible". The existing
      // supervisor supplies a second signal once the launched UI is alive.
      // Keep startup and recovery feedback animated until that handoff.
      anotherRuntimeOwnsDisplay = Boolean(
        watchdog?.expected
        && watchdog.expected !== 'launchpad'
        && watchdog.heartbeatSeen
        && !watchdog.recovering
        && !status.report,
      );
      publish();
    },
    stop() {
      window.removeEventListener('focus', focus);
      window.removeEventListener('blur', blur);
      document.removeEventListener('visibilitychange', visibility);
    },
  };
}
