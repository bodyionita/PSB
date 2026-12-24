import { useState } from 'react';
import { cupaApi } from '../api';
import { Medallion, MEDALLION, Notice } from '../parts';
import type { Seat, Snapshot } from '../types';
import { useCommand, type useGame } from '../useGame';

export function IdentityScreen({
  game,
  live,
}: {
  game: Snapshot;
  live: ReturnType<typeof useGame>;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const [hostCode, setHostCode] = useState('');
  const { run, pending, error, clearError } = useCommand(live.apply, live.refetch);
  const started = game.phase !== 'LOBBY';

  const available = (seat: Seat) =>
    (!started || seat.inLot) && (seat.state === 'free' || seat.isHost);
  // A name taken on another phone in the meantime stops being selected.
  const choice = game.roster.find((seat) => seat.seat === picked && available(seat));

  return (
    <main className="cupa-body">
      <div className="cupa-hero">
        <Medallion drawing={MEDALLION.barman} size={112} />
        <h1>The Price Is Right</h1>
      </div>
      <h2 className="cupa-center">Cine joaca?</h2>
      <p className="cupa-center">
        {started ? 'Partida a inceput. Alege-ti numele ca sa revii.' : 'Alege-ti numele.'}
      </p>
      <div className="cupa-names" role="group" aria-label="Jucatori">
        {game.roster.map((seat) => {
          const selected = choice?.seat === seat.seat;
          return (
            <button
              key={seat.seat}
              type="button"
              className="cupa-name"
              data-state={selected ? 'selected' : seat.state}
              aria-pressed={selected}
              disabled={!available(seat) || pending}
              onClick={() => {
                setPicked(seat.seat);
                clearError();
              }}
            >
              {seat.name}
              <small>
                {selected
                  ? 'Selectat'
                  : started && !seat.inLot
                    ? 'Nu joaca'
                    : seat.state === 'free'
                      ? 'Liber'
                      : 'Ocupat'}
              </small>
            </button>
          );
        })}
      </div>
      <form
        className="cupa-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (!choice || pending) return;
          void run(() =>
            cupaApi.join(game.gameId, choice.seat, choice.isHost ? hostCode : null),
          );
        }}
      >
        {choice?.isHost && (
          <>
            <label htmlFor="cupa-host-code">Codul de gazda</label>
            <input
              id="cupa-host-code"
              className="cupa-input"
              type="password"
              value={hostCode}
              onChange={(event) => setHostCode(event.target.value)}
              autoComplete="off"
              maxLength={100}
            />
          </>
        )}
        {error && <Notice>{error}</Notice>}
        <button
          type="submit"
          className="cupa-button"
          disabled={!choice || pending || (choice.isHost && !hostCode.trim())}
        >
          {choice ? `Continua ca ${choice.name}` : 'Alege un nume'}
        </button>
      </form>
    </main>
  );
}
