import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { fetchUsbTransfer } from './api';
import type { UsbTransferStatus } from './types';

function useUsbTransferState() {
  const [usb, updateUsb] = useState<UsbTransferStatus | null>(null);
  const revision = useRef(0);
  const [error, setError] = useState('');
  const setUsb = useCallback((next: UsbTransferStatus) => {
    revision.current++;
    updateUsb(next);
    setError('');
  }, []);
  const mounted = useRef(true);
  const refreshing = useRef(false);
  const refresh = useCallback(async () => {
    if (refreshing.current) return;
    refreshing.current = true;
    const requestRevision = revision.current;
    try {
      const result = await fetchUsbTransfer();
      if (mounted.current && revision.current === requestRevision) { updateUsb(result.usb); setError(''); }
    } catch (caught) {
      if (mounted.current && revision.current === requestRevision) { updateUsb(null); setError(caught instanceof Error ? caught.message : 'Unable to check USB.'); }
    } finally { refreshing.current = false; }
  }, []);
  useEffect(() => {
    mounted.current = true;
    void refresh();
    const timer = window.setInterval(() => void refresh(), 4000);
    return () => { mounted.current = false; window.clearInterval(timer); };
  }, [refresh]);
  return { usb, setUsb, error, refresh };
}

const UsbStatusContext = createContext<ReturnType<typeof useUsbTransferState> | null>(null);

export function UsbStatusProvider({ children }: { children: ReactNode }) {
  const state = useUsbTransferState();
  return <UsbStatusContext.Provider value={state}>{children}</UsbStatusContext.Provider>;
}

export function useUsbStatus() {
  const context = useContext(UsbStatusContext);
  if (!context) throw new Error('USB status requires a provider.');
  return context;
}

export function isUsbTransferActive(usb: UsbTransferStatus | null) {
  return usb?.mode === 'usb' || (usb?.installed === true && usb.localMounted === false);
}
