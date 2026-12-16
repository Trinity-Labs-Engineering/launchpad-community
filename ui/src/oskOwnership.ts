export interface OnScreenKeyboardWindow {
  __artemisSharedOnScreenKeyboard?: boolean;
}

export const LAUNCHPAD_ORIGINS = new Set([
  'http://127.0.0.1:8764',
  'http://localhost:8764',
]);

export function isLaunchpadOrigin(origin: string): boolean {
  return LAUNCHPAD_ORIGINS.has(origin);
}

/** Claim the one keyboard instance allowed to own a document's focus events. */
export function claimOnScreenKeyboard(target: object): boolean {
  const state = target as OnScreenKeyboardWindow;
  if (state.__artemisSharedOnScreenKeyboard) return false;
  state.__artemisSharedOnScreenKeyboard = true;
  return true;
}
