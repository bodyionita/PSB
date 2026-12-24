// The quiz's own client. Deliberately separate from src/api/client.ts: a guest's 401 here means
// "ask for the group code", never "go to the Braindan login".
import { API_BASE } from '../../config';
import { serverClock } from './clock';
import type { HostCommand, Snapshot, Status } from './types';

const BASE = `${API_BASE}/cupa-faraonului`;
const TIMEOUT_MS = 5_000;
const RETRY_DELAY_MS = 500;

export const EVENTS_URL = `${BASE}/events`;

export class CupaError extends Error {
  constructor(
    /** 0 when no usable answer came back, so the outcome is unknown. */
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
    this.name = 'CupaError';
  }

  get outcomeUnknown() {
    return this.status === 0 || this.status >= 500;
  }
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const abort = new AbortController();
  const timer = window.setTimeout(() => abort.abort(), TIMEOUT_MS);
  const sentAt = performance.now();
  try {
    const response = await fetch(`${BASE}/${path}`, {
      method: body === undefined ? 'GET' : 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      signal: abort.signal,
      ...(body === undefined
        ? {}
        : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    });
    const data = (await response.json()) as T & { code?: string; detail?: unknown };
    if (!response.ok) {
      const detail = typeof data.detail === 'string' ? data.detail : 'Ceva nu a mers. Mai incearca.';
      throw new CupaError(response.status, data.code ?? 'ERROR', detail);
    }
    const { serverNow } = data as Partial<Snapshot>;
    if (serverNow !== undefined) serverClock.sample(serverNow, sentAt, performance.now());
    return data;
  } catch (error) {
    if (error instanceof CupaError) throw error;
    throw new CupaError(0, 'NETWORK', 'Fara conexiune. Mai incercam.');
  } finally {
    window.clearTimeout(timer);
  }
}

/**
 * Send a command until its outcome is known. Every command is idempotent on the server, so the
 * identical body can be repeated after a lost response without happening twice.
 */
async function command<T>(path: string, body: unknown, attempts = 4): Promise<T> {
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await call<T>(path, body);
    } catch (error) {
      const retry = error instanceof CupaError && error.outcomeUnknown && error.code !== 'DISABLED';
      if (!retry || attempt >= attempts) throw error;
      await new Promise((resolve) => window.setTimeout(resolve, RETRY_DELAY_MS * attempt));
    }
  }
}

export const cupaApi = {
  status: () => call<Status>('status'),
  enter: (code: string) => command<Status>('enter', { code }),
  logout: () => command<Status>('logout', {}),
  snapshot: () => call<Snapshot>('snapshot'),
  join: (gameId: string, seat: number, hostCode: string | null) =>
    command<Snapshot>('join', { gameId, seat, hostCode }),
  leave: (gameId: string) => command<Snapshot>('leave', { gameId }),
  release: (gameId: string, seat: number) => command<Snapshot>('release', { gameId, seat }),
  start: (host: HostCommand, setId: string, absentSeats: number[]) =>
    command<Snapshot>('start', { ...host, setId, absentSeats }),
  next: (host: HostCommand) => command<Snapshot>('next', host),
  newGame: (host: HostCommand) => command<Snapshot>('new-game', host),
  reset: (expectedGameId: string, idempotencyKey: string) =>
    command<Snapshot>('reset', { expectedGameId, idempotencyKey }),
  // Long enough to cover the whole answer window; the server refuses it once that is over.
  answer: (gameId: string, questionIndex: number, value: string) =>
    command<Snapshot>('answer', { gameId, questionIndex, value }, 12),
};
