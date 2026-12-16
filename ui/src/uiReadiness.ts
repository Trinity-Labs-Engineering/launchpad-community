/** Report the loaded UI only after paint, retrying a lost startup callback. */
export function startUiReadinessReporting(report: () => Promise<{ ok: boolean }>): () => void {
  let cancelled = false;
  let frame = 0;
  let retry = 0;

  const attempt = async () => {
    try {
      const result = await report();
      if (!result.ok) {
        throw new Error('Launchpad did not accept UI readiness.');
      }
    } catch {
      if (!cancelled) {
        retry = window.setTimeout(() => void attempt(), 1000);
      }
    }
  };

  frame = window.requestAnimationFrame(() => {
    if (cancelled) return;
    frame = window.requestAnimationFrame(() => {
      if (!cancelled) void attempt();
    });
  });

  return () => {
    cancelled = true;
    window.cancelAnimationFrame(frame);
    window.clearTimeout(retry);
  };
}
