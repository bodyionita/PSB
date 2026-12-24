import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { cupaApi } from './api';
import { HostPanel } from './HostPanel';
import { Logout } from './Logout';
import { CountdownScreen } from './screens/CountdownScreen';
import { HomeScreen } from './screens/HomeScreen';
import { IdentityScreen } from './screens/IdentityScreen';
import { LobbyScreen } from './screens/LobbyScreen';
import { QuestionScreen } from './screens/QuestionScreen';
import { ResultsScreen } from './screens/ResultsScreen';
import type { Snapshot } from './types';
import { forgetGame, useGame } from './useGame';

// Remembered per tab, so a refresh in the middle of a question lands back in it while opening the
// link anew shows the front page with "Reia ca …".
const INSIDE_KEY = 'cupa.inside';

function readInside() {
  try {
    return sessionStorage.getItem(INSIDE_KEY) === '1';
  } catch {
    return false; // storage can be blocked in private mode
  }
}

export function CupaApp() {
  const [inside, setInside] = useState(readInside);
  const client = useQueryClient();
  const status = useQuery({
    queryKey: ['cupa', 'status'],
    queryFn: cupaApi.status,
    networkMode: 'always',
    refetchInterval: inside ? false : 5_000,
  });
  const live = useGame(inside);
  const { game, error } = live;

  const go = (next: boolean) => {
    setInside(next);
    try {
      sessionStorage.setItem(INSIDE_KEY, next ? '1' : '0');
    } catch {
      // only the refresh shortcut is lost
    }
  };

  const evicted = error?.code === 'NO_SESSION' || error?.code === 'DISABLED';
  const refetchStatus = status.refetch;
  useEffect(() => {
    if (!inside || !evicted) return;
    go(false);
    void refetchStatus();
  }, [inside, evicted, refetchStatus]);

  if (!inside || evicted) {
    return (
      <HomeScreen
        status={status.data}
        offline={status.isError}
        onEnter={() => {
          forgetGame(client); // or the error that led here would lead straight back
          go(true);
        }}
        onStatus={() => void refetchStatus()}
      />
    );
  }

  return (
    <div className="cupa-page">
      <header className="cupa-header">
        <strong>Cupa Faraonului</strong>
        {game?.me && <span>{game.me.name}</span>}
        {game?.allowedActions.includes('release') && <HostPanel live={live} game={game} />}
        <Logout
          game={game}
          onDone={(next) => {
            client.setQueryData(['cupa', 'status'], next); // or the front page would offer the old name
            go(false);
          }}
        />
      </header>
      {error && (
        <p className="cupa-strip" role="status">
          Reconectare…
        </p>
      )}
      {game?.demo && <p className="cupa-strip cupa-strip--demo">Repetitie cu intrebari demo</p>}
      {game ? <Screen game={game} live={live} /> : <p className="cupa-wait">Se incarca…</p>}
    </div>
  );
}

function Screen({ game, live }: { game: Snapshot; live: ReturnType<typeof useGame> }) {
  const [choosing, setChoosing] = useState(false);
  const { me, phase, opensAt, closesAt, question, result } = game;
  const step = `${game.gameId}:${game.questionIndex}`;
  // The final result is public to the group, so a phone without a seat gets a way to take one: the
  // host may have to recover theirs in order to open a new game.
  if (result && question && (me || !choosing)) {
    return (
      <ResultsScreen
        key={step}
        game={game}
        result={result}
        unit={question.unit}
        live={live}
        onChooseName={() => setChoosing(true)}
      />
    );
  }
  if (!me) return <IdentityScreen key={game.gameId} game={game} live={live} />;
  if (phase === 'LOBBY') return <LobbyScreen game={game} live={live} />;
  if (phase === 'COUNTDOWN' && opensAt !== null) {
    return <CountdownScreen key={step} game={game} opensAt={opensAt} />;
  }
  if (phase === 'OPEN' && question && closesAt !== null && opensAt !== null) {
    return (
      <QuestionScreen
        key={step}
        game={game}
        question={question}
        opensAt={opensAt}
        closesAt={closesAt}
        live={live}
      />
    );
  }
  return <p className="cupa-wait">Se incarca…</p>;
}
