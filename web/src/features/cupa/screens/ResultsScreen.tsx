import { useState } from 'react';
import { cupaApi } from '../api';
import { formatNumber, pointsText, twoDigits } from '../format';
import { ConfirmDialog, Medallion, MEDALLION } from '../parts';
import type { HostCommand, Result, Snapshot, Standing } from '../types';
import { hostCommand, useCommand, type useGame } from '../useGame';

type Tab = 'question' | 'standings';

export function ResultsScreen({
  game,
  result,
  unit,
  live,
  onChooseName,
}: {
  game: Snapshot;
  result: Result;
  unit: string;
  live: ReturnType<typeof useGame>;
  onChooseName: () => void;
}) {
  // The end of a round puts the standings first.
  const [tab, setTab] = useState<Tab>(result.roundStandings ? 'standings' : 'question');
  const [command, setCommand] = useState<HostCommand | null>(null);
  const { run, pending, error, clearError } = useCommand(live.apply, live.refetch);
  const finished = game.phase === 'FINISHED';
  const mySeat = game.me?.seat;
  const mine = result.rows.find((row) => row.seat === mySeat);
  const upcoming = game.questionIndex + 1;
  const ask = () => {
    clearError();
    setCommand(hostCommand(game));
  };

  return (
    <main className="cupa-body">
      <div className="cupa-hero">
        <p className="cupa-gold">
          Raspuns corect / {twoDigits(game.questionIndex)} din {game.total}
        </p>
        <h1 className="cupa-answer">
          {formatNumber(result.correct)} {unit}
        </h1>
        {mine && (
          <>
            <p>
              {mine.value === null
                ? 'Fara raspuns'
                : `Ai estimat ${formatNumber(mine.value)} ${unit} · Eroare ${mine.errorLabel}`}
            </p>
            <p className="cupa-gold cupa-earned">+{pointsText(mine.points)}</p>
          </>
        )}
      </div>

      <div className="cupa-tabs" role="group" aria-label="Ce vezi">
        <button type="button" aria-pressed={tab === 'question'} onClick={() => setTab('question')}>
          Intrebarea
        </button>
        <button type="button" aria-pressed={tab === 'standings'} onClick={() => setTab('standings')}>
          {finished ? 'Podium' : 'Clasament'}
        </button>
      </div>

      {/* Phones show the chosen panel; wide screens have room for both and hide the tabs. */}
      <div className="cupa-panels" data-tab={tab}>
        <div className="cupa-panel" data-panel="question">
          <QuestionResult game={game} result={result} unit={unit} mySeat={mySeat} />
        </div>
        <div className="cupa-panel" data-panel="standings">
          {finished && <Podium standings={result.standings} />}
          {result.roundStandings && !finished && (
            <Table
              title={`Runda ${game.round?.number}: ${game.round?.title}`}
              rows={result.roundStandings}
              mySeat={mySeat}
            />
          )}
          <Table
            title={finished ? 'Clasament final' : `Clasament dupa ${game.questionIndex}`}
            rows={result.standings}
            mySeat={mySeat}
            outOf={finished ? result.maxPoints : undefined}
          />
          {finished && result.roundStandings && (
            <Table
              title={`Runda ${game.round?.number}: ${game.round?.title}`}
              rows={result.roundStandings}
              mySeat={mySeat}
            />
          )}
        </div>
      </div>

      {game.allowedActions.includes('next') && (
        <button type="button" className="cupa-button cupa-button--dark" onClick={ask}>
          Pregateste intrebarea {upcoming}
        </button>
      )}
      {game.allowedActions.includes('newGame') && (
        <button type="button" className="cupa-link" onClick={ask}>
          Partida noua
        </button>
      )}
      {!game.me && (
        <button type="button" className="cupa-link" onClick={onChooseName}>
          Alege-ti numele
        </button>
      )}
      {!finished && !game.me?.isHost && (
        <p className="cupa-center cupa-hint">Gazda pregateste intrebarea {upcoming}.</p>
      )}

      {command && !finished && (
        <ConfirmDialog
          title={`Pornesti intrebarea ${upcoming} din ${game.total}?`}
          confirmLabel="Porneste 3–2–1"
          pending={pending}
          error={error}
          onCancel={() => setCommand(null)}
          onConfirm={() => void run(() => cupaApi.next(command))}
        />
      )}
      {command && finished && (
        <ConfirmDialog
          title="Deschizi o partida noua?"
          confirmLabel="Deschide partida noua"
          pending={pending}
          error={error}
          onCancel={() => setCommand(null)}
          onConfirm={() => void run(() => cupaApi.newGame(command))}
        >
          <p>
            Toti isi aleg din nou numele, iar podiumul acesta dispare de pe telefoane. Rezultatele
            raman salvate pe server. Copiaza-le pe hartie intai.
          </p>
        </ConfirmDialog>
      )}
    </main>
  );
}

function QuestionResult({
  game,
  result,
  unit,
  mySeat,
}: {
  game: Snapshot;
  result: Result;
  unit: string;
  mySeat: number | undefined;
}) {
  return (
    <>
      <p className="cupa-prompt">{game.question?.prompt}</p>
      {game.question?.hint && <p className="cupa-clue">{game.question.hint}</p>}
      <table className="cupa-table">
        <caption>Rezultatele intrebarii</caption>
        <thead>
          <tr>
            <th scope="col">Nume</th>
            <th scope="col">Estimare ({unit})</th>
            <th scope="col">Puncte</th>
          </tr>
        </thead>
        <tbody>
          {result.rows.map((row) => (
            <tr key={row.seat} data-mine={row.seat === mySeat}>
              <th scope="row">{row.name}</th>
              <td>
                {row.value === null ? (
                  'Fara raspuns'
                ) : (
                  <>
                    {formatNumber(row.value)}
                    <small>Eroare {row.errorLabel}</small>
                  </>
                )}
              </td>
              <td>
                <strong>+{row.points}</strong>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <aside className="cupa-fact">
        <p>{result.fact}</p>
        <a href={result.sourceUrl} target="_blank" rel="noopener noreferrer">
          Vezi sursa: {result.sourceTitle}
        </a>
        <small>Data de referinta: {result.referenceDate.split('-').reverse().join('.')}</small>
      </aside>
    </>
  );
}

function Table({
  title,
  rows,
  mySeat,
  outOf,
}: {
  title: string;
  rows: Standing[];
  mySeat: number | undefined;
  outOf?: number | undefined;
}) {
  return (
    <table className="cupa-table cupa-table--standings">
      <caption>{title}</caption>
      <thead>
        <tr>
          <th scope="col">Loc</th>
          <th scope="col">Nume</th>
          <th scope="col">{outOf ? `Scor din ${outOf}` : 'Puncte'}</th>
          <th scope="col">Exacte</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.seat} data-mine={row.seat === mySeat}>
            <td>{row.place}</td>
            <th scope="row">{row.name}</th>
            <td>
              <strong>{row.points}</strong>
            </td>
            <td>{row.exact}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Podium({ standings }: { standings: Standing[] }) {
  const steps = [2, 1, 3]
    .map((place) => ({ place, people: standings.filter((row) => row.place === place) }))
    .filter((step) => step.people.length > 0);
  return (
    <section className="cupa-podium" aria-label="Podium">
      <Medallion drawing={MEDALLION.cocktails} size={136} />
      <ol>
        {steps.map(({ place, people }) => (
          <li key={place} data-place={place}>
            <span>{people.map((row) => row.name).join(', ')}</span>
            <strong>
              <span className="cupa-visually-hidden">Locul </span>
              {place}
            </strong>
          </li>
        ))}
      </ol>
    </section>
  );
}
