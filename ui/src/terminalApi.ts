export class DevicePasswordRequired extends Error {}

export async function terminalRequest<T = { ok: boolean }>(action: string, body: object, signal?: AbortSignal, endpoint: 'terminal' | 'package-session' = 'terminal'): Promise<T> {
  const response = await fetch(`/api/${endpoint}/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: signal ?? AbortSignal.timeout(5000),
  });
  const payload = await response.json();
  if (response.status === 409 && payload.devicePasswordRequired) throw new DevicePasswordRequired(payload.message);
  if (!response.ok) throw new Error(payload.message || 'Terminal connection failed.');
  return payload as T;
}
