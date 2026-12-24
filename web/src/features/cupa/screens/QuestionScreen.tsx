import { useEffect, useRef, useState, type FormEvent } from 'react';
import { cupaApi } from '../api';
import { useRemaining } from '../clock';
import { formatNumber, isEstimate, looksLikeThousands, normalizeEstimate, twoDigits } from '../format';
import { Notice } from '../parts';
import type { Question, Snapshot } from '../types';
import { useCommand, type useGame } from '../useGame';

/** Keep a draft across a refresh, for this question only. */
function useDraft(key: string) {
  const storageKey = `cupa.draft.${key}`;
  const [draft, setDraft] = useState(() => {
    try {
      return sessionStorage.getItem(storageKey) ?? '';
    } catch {
      return '';
    }
  });
  const update = (value: string) => {
    setDraft(value);
    try {
      sessionStorage.setItem(storageKey, value);
    } catch {
      // the draft still lives in memory
    }
  };
  return [draft, update] as const;
}

/** iOS overlays the keyboard on the page: make room for it and keep the send button in view. */
function useKeyboardRoom(form: React.RefObject<HTMLFormElement>) {
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const adjust = () => {
      const covered = Math.max(0, window.innerHeight - viewport.height);
      document.documentElement.style.setProperty('--cupa-keyboard', `${covered}px`);
      if (!form.current?.contains(document.activeElement)) return;
      const below = form.current.getBoundingClientRect().bottom - viewport.offsetTop - viewport.height;
      if (below > 0) window.scrollBy({ top: below + 8 });
    };
    viewport.addEventListener('resize', adjust);
    return () => {
      viewport.removeEventListener('resize', adjust);
      document.documentElement.style.removeProperty('--cupa-keyboard');
    };
  }, [form]);
}

export function QuestionScreen({
  game,
  question,
  opensAt,
  closesAt,
  live,
}: {
  game: Snapshot;
  question: Question;
  opensAt: number;
  closesAt: number;
  live: ReturnType<typeof useGame>;
}) {
  const remaining = useRemaining(closesAt);
  const [draft, setDraft] = useDraft(`${game.gameId}.${game.questionIndex}`);
  const { run, pending, error, clearError } = useCommand(live.apply, live.refetch);
  const form = useRef<HTMLFormElement>(null);
  useKeyboardRoom(form);

  const over = remaining <= 0;
  const seconds = Number.isFinite(remaining) ? Math.ceil(remaining / 1000) : null;
  const share = Number.isFinite(remaining) ? Math.min(1, remaining / (closesAt - opensAt)) : 1;
  const text = draft.trim();
  const valid = isEstimate(text);
  const sent = game.ownSubmission;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!valid || pending || over) return;
    void run(() => cupaApi.answer(game.gameId, game.questionIndex, text));
  };

  return (
    <main className="cupa-body cupa-question">
      <div className="cupa-question__meta">
        <span>
          {twoDigits(game.questionIndex)} / {game.total} · {game.round?.title}
        </span>
        <strong className="cupa-timer" role="timer" data-late={remaining <= 5_000}>
          {seconds ?? '…'} s
        </strong>
      </div>
      <div className="cupa-progress" aria-hidden="true">
        <div style={{ transform: `scaleX(${share})` }} />
      </div>
      <h1 data-long={question.prompt.length > 110}>{question.prompt}</h1>
      {question.hint && <p className="cupa-clue">{question.hint}</p>}
      {sent !== null ? (
        <div className="cupa-sent" role="status">
          <strong>Trimis</strong>
          <span className="cupa-sent__value">
            {formatNumber(sent)} {question.unit}
          </span>
          <span>
            {game.answeredCount} din {game.lotSize} au raspuns
          </span>
        </div>
      ) : (
        <form ref={form} className="cupa-form" onSubmit={submit}>
          <label htmlFor="cupa-estimate">Estimarea ta, in {question.unit}</label>
          <div className="cupa-field" data-invalid={text !== '' && !valid}>
            <input
              id="cupa-estimate"
              value={draft}
              onChange={(event) => {
                setDraft(event.target.value);
                clearError();
              }}
              inputMode="decimal"
              enterKeyHint="send"
              autoComplete="off"
              maxLength={20}
              readOnly={pending || over}
              aria-describedby="cupa-estimate-hint"
            />
            <span aria-hidden="true">{question.unit}</span>
          </div>
          {error && <Notice>{error}</Notice>}
          <button type="submit" className="cupa-button" disabled={!valid || pending || over}>
            {over ? 'Timpul a expirat' : pending ? 'Se trimite…' : 'Trimite estimarea'}
          </button>
          <p id="cupa-estimate-hint" className="cupa-hint" aria-live="polite">
            {text !== '' && !valid
              ? 'Doar cifre, cu cel mult 6 zecimale. Fara separator de mii.'
              : looksLikeThousands(text)
                ? `Atentie: punctul si virgula sunt zecimale. Ai scris ${formatNumber(normalizeEstimate(text))}, nu ${text.replace(/[.,]/, '')}.`
                : 'Odata trimisa, estimarea ramane blocata.'}
          </p>
          <p className="cupa-hint">
            {game.answeredCount} din {game.lotSize} au raspuns
          </p>
        </form>
      )}
    </main>
  );
}
