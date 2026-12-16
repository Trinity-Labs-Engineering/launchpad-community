import { createContext, useContext, useEffect, useRef } from 'react';

export const PageBackContext = createContext<(handler: (() => void) | null) => void>(() => {});

/** Register a return path for a view nested inside a Launchpad page. */
export function usePageBack(active: boolean, handler: () => void) {
  const register = useContext(PageBackContext);
  const latest = useRef(handler);
  latest.current = handler;
  useEffect(() => {
    if (!active) return;
    register(() => latest.current());
    return () => register(null);
  }, [active, register]);
}
