import { useState } from 'react';
import { cupaApi } from '../api';
import { ConfirmDialog, Medallion, MEDALLION, Notice } from '../parts';
import type { HostCommand, Snapshot } from '../types';
import { hostCommand, useCommand, type useGame } from '../useGame';

export function LobbyScreen({ game, live }: { game: Snapshot; live: ReturnType<typeof useGame> }) {
  const [command, setCommand] = useState<HostCommand | null>(null);
  const leaving = useCommand(live.apply, live.refetch);
  const starting = useCommand(live.apply, live.refetch);
  const present = game.roster.filter((seat) => seat.state !== 'free');
  const absent = game.roster.filter((seat) => seat.state === 'free');
  const connected = present.filter((seat) => seat.connected).length;
  const absentNames = absent.map((seat) => seat.name).join(', ');

  return (
    <main className="cupa-body">
      <div className="cupa-hero">
        <Medallion drawing={MEDALLION.clock} size={112} />
        <h1>Esti {game.me?.name}</h1>
        <p role="status">
          {connected} din {game.roster.length} conectati
        </p>
      </div>
      <ul className="cupa-seats">
        {game.roster.map((seat) => (
          <li key={seat.seat} data-state={seat.state}>
            {seat.name}
            <small>
              {seat.state === 'free' ? 'Lipseste' : seat.connected ? 'Pregatit' : 'Deconectat'}
            </small>
          </li>
        ))}
      </ul>
      <section className="cupa-rules" aria-label="Reguli">
        <h2>Cat de aproape esti?</h2>
        <dl>
          <div>
            <dt>Exact</dt>
            <dd>5</dd>
          </div>
          <div>
            <dt>pana la 5%</dt>
            <dd>3</dd>
          </div>
          <div>
            <dt>pana la 20%</dt>
            <dd>2</dd>
          </div>
          <div>
            <dt>pana la 30%</dt>
            <dd>1</dd>
          </div>
        </dl>
        <p>Peste sau sub, conteaza la fel. O singura estimare de intrebare, in 30 de secunde.</p>
      </section>
      {game.me?.isHost ? (
        <>
          {!game.packReady && <Notice>Setul de intrebari nu este incarcat pe server.</Notice>}
          <button
            type="button"
            className="cupa-button cupa-button--dark"
            disabled={!game.packReady}
            onClick={() => {
              starting.clearError();
              setCommand(hostCommand(game));
            }}
          >
            Start proba
          </button>
        </>
      ) : (
        <p className="cupa-center">Gazda porneste proba cand sunteti gata.</p>
      )}
      {leaving.error && <Notice>{leaving.error}</Notice>}
      <button
        type="button"
        className="cupa-link"
        disabled={leaving.pending}
        onClick={() => void leaving.run(() => cupaApi.leave(game.gameId))}
      >
        Nu sunt {game.me?.name}, aleg alt nume
      </button>
      {command && (
        <ConfirmDialog
          title={`Pornesti intrebarea 1 din ${game.total} pentru ${present.length} ${present.length === 1 ? 'jucator' : 'jucatori'}?`}
          confirmLabel={absent.length ? `Porneste fara ${absentNames}` : 'Porneste 3–2–1'}
          pending={starting.pending}
          error={starting.error}
          onCancel={() => setCommand(null)}
          onConfirm={() =>
            void starting.run(() =>
              cupaApi.start(
                command,
                absent.map((seat) => seat.seat),
              ),
            )
          }
        >
          {absent.length > 0 && (
            <p>
              Lipsesc: <strong>{absentNames}</strong>. Nu mai pot intra in aceasta partida.
            </p>
          )}
        </ConfirmDialog>
      )}
    </main>
  );
}
