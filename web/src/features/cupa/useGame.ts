import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { CupaError, cupaApi, EVENTS_URL } from './api';
import { serverClock } from './clock';
import type { HostCommand, Snapshot } from './types';

const KEY = ['cupa', 'snapshot'];
const POLL_MS = 1_500;
const POLL_WITH_EVENTS_MS = 5_000;
const BOUNDARY_RETRY_MS = 250;

/** Drop the last snapshot and its error, so that entering again starts from nothing. */
export const forgetGame = (client: QueryClient) => client.removeQueries({ queryKey: KEY });

/** The later of two snapshots, so a delayed response can never move the screen backwards. */
function latest(current: Snapshot | undefined, incoming: Snapshot): Snapshot {
  if (!current) return incoming;
  const order =
    incoming.gameNumber - current.gameNumber ||
    incoming.seq - current.seq ||
    incoming.serverNow - current.serverNow;
  return order >= 0 ? incoming : current;
}

/**
 * The live game. Polling alone is sufficient; server events only make it prompt, and the timer at
 * the end of a timed phase makes all phones ask for the next one at the same moment.
 */
export function useGame(enabled: boolean) {
  const client = useQueryClient();
  const [eventsAlive, setEventsAlive] = useState(false);

  const query = useQuery<Snapshot, CupaError>({
    queryKey: KEY,
    queryFn: async () => {
      const incoming = await cupaApi.snapshot();
      // Read the cache only now: a command may have moved it on while this poll was travelling.
      return latest(client.getQueryData<Snapshot>(KEY), incoming);
    },
    enabled,
    retry: false,
    staleTime: 0,
    networkMode: 'always',
    refetchInterval: eventsAlive ? POLL_WITH_EVENTS_MS : POLL_MS,
  });
  const { data: game, error, refetch } = query;

  const apply = useCallback(
    (incoming: Snapshot) => {
      client.setQueryData<Snapshot>(KEY, (current) => latest(current, incoming));
    },
    [client],
  );

  // Server events, and a fresh clock plus state whenever the phone wakes up.
  useEffect(() => {
    if (!enabled) return;
    let source: EventSource | null = null;
    const close = () => {
      source?.close();
      source = null;
      setEventsAlive(false);
    };
    const open = () => {
      if (source) return;
      source = new EventSource(EVENTS_URL);
      source.onopen = () => setEventsAlive(true);
      source.onerror = () => {
        setEventsAlive(false);
        // The browser reconnects by itself unless the server refused; polling covers both.
        if (source?.readyState === EventSource.CLOSED) source = null;
      };
      source.onmessage = (event: MessageEvent<string>) => {
        const hint = JSON.parse(event.data) as { gameId: string; seq: number };
        const seen = client.getQueryData<Snapshot>(KEY);
        if (!seen || seen.gameId !== hint.gameId || seen.seq < hint.seq) void refetch();
      };
    };
    const wake = () => {
      if (document.visibilityState === 'hidden') {
        close();
        return;
      }
      serverClock.reset();
      void refetch();
      open();
    };
    open();
    document.addEventListener('visibilitychange', wake);
    window.addEventListener('pageshow', wake);
    window.addEventListener('online', wake);
    return () => {
      document.removeEventListener('visibilitychange', wake);
      window.removeEventListener('pageshow', wake);
      window.removeEventListener('online', wake);
      close();
    };
  }, [client, enabled, refetch]);

  // Ask again exactly when the timed phase ends, and keep asking until the server has moved on.
  const boundary =
    game?.phase === 'COUNTDOWN' ? game.opensAt : game?.phase === 'OPEN' ? game.closesAt : null;
  useEffect(() => {
    if (!enabled || boundary === null) return;
    let timer = 0;
    let stopped = false;
    const arm = () => {
      const left = serverClock.until(boundary);
      if (left > 0) {
        timer = window.setTimeout(arm, Math.min(left, 1_000));
        return;
      }
      void refetch().finally(() => {
        if (!stopped) timer = window.setTimeout(arm, BOUNDARY_RETRY_MS);
      });
    };
    arm();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [boundary, enabled, refetch]);

  return useMemo(
    () => ({ game, error, apply, refetch: async () => void (await refetch()) }),
    [game, error, apply, refetch],
  );
}

/** Freeze what the host sees now into a command with its own idempotency key. */
export function hostCommand(game: Snapshot): HostCommand {
  return {
    expectedGameId: game.gameId,
    expectedPhase: game.phase,
    expectedQuestionIndex: game.questionIndex,
    expectedRevision: game.revision,
    idempotencyKey: crypto.randomUUID(),
  };
}

/** Run one command at a time, keeping its pending and error state for the button that sent it. */
export function useCommand(apply: (snapshot: Snapshot) => void, resync: () => Promise<void>) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(
    async (send: () => Promise<Snapshot>): Promise<boolean> => {
      setPending(true);
      setError(null);
      try {
        apply(await send());
        return true;
      } catch (failure) {
        await resync(); // explain the refusal next to the state that caused it
        setError(failure instanceof CupaError ? failure.message : 'Ceva nu a mers. Mai incearca.');
        return false;
      } finally {
        setPending(false);
      }
    },
    [apply, resync],
  );

  return { run, pending, error, clearError: useCallback(() => setError(null), []) };
}
