import { useState } from 'react';
import { cupaApi } from '../api';
import { questionsText } from '../format';
import { ConfirmDialog, Medallion, MEDALLION, Notice } from '../parts';
import type { HostCommand, QuestionSet, Snapshot } from '../types';
import { hostCommand, useCommand, type useGame } from '../useGame';

export function LobbyScreen({ game, live }: { game: Snapshot; live: ReturnType<typeof useGame> }) {
  // What the dialog confirms, frozen: a set replaced meanwhile must be refused, not swapped.
  const [start, setStart] = useState<{ command: HostCommand; set: QuestionSet } | null>(null);
  const leaving = useCommand(live.apply, live.refetch);
  const starting = useCommand(live.apply, live.refetch);
  const present = game.roster.filter((seat) => seat.state !== 'free');
  const absent = game.roster.filter((seat) => seat.state === 'free');
  const connected = present.filter((seat) => seat.connected).length;
  // One set needs no choice. With more, none is preselected: starting the wrong one spoils it.
  const sets = game.sets ?? []; // a deploy serves this page before the new server is up
  const [chosen, setChosen] = useState<string | null>(null);
  const [only] = sets.length === 1 ? sets : [];
  const set = only ?? sets.find((one) => one.id === chosen);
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
            <dd>7</dd>
          </div>
          <div>
            <dt>pana la 5%</dt>
            <dd>4</dd>
          </div>
          <div>
            <dt>pana la 20%</dt>
            <dd>3</dd>
          </div>
          <div>
            <dt>pana la 30%</dt>
            <dd>2</dd>
          </div>
          <div>
            <dt>pana la 50%</dt>
            <dd>1</dd>
          </div>
        </dl>
        <p>Peste sau sub, conteaza la fel. O singura estimare de intrebare, in 30 de secunde.</p>
      </section>
      {game.me?.isHost ? (
        <>
          {sets.length === 0 && <Notice>Niciun set de intrebari nu este incarcat.</Notice>}
          {sets.length > 0 && (
            <fieldset className="cupa-sets">
              <legend>Ce set jucam?</legend>
              {sets.map((one) => (
                <label key={one.id}>
                  <input
                    type="radio"
                    name="cupa-set"
                    checked={one === set}
                    onChange={() => setChosen(one.id)}
                  />
                  <span>
                    {one.name}
                    <small>
                      {questionsText(one.questions)}
                      {one.demo && ' · demo'}
                      {one.played && ' · deja jucat'}
                    </small>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          <button
            type="button"
            className="cupa-button cupa-button--dark"
            disabled={!set}
            onClick={() => {
              if (!set) return;
              starting.clearError();
              setStart({ command: hostCommand(game), set });
            }}
          >
            {set || sets.length === 0 ? 'Start proba' : 'Alege setul mai intai'}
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
      {start && (
        <ConfirmDialog
          title={`Pornesti „${start.set.name}” pentru ${present.length} ${present.length === 1 ? 'jucator' : 'jucatori'}?`}
          confirmLabel={absent.length ? `Porneste fara ${absentNames}` : 'Porneste 3–2–1'}
          pending={starting.pending}
          error={starting.error}
          onCancel={() => setStart(null)}
          onConfirm={() =>
            void starting.run(() =>
              cupaApi.start(
                start.command,
                start.set.id,
                absent.map((seat) => seat.seat),
              ),
            )
          }
        >
          <p>
            {questionsText(start.set.questions)}
            {start.set.played && <strong>. Atentie: setul acesta a mai fost jucat</strong>}.
          </p>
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
