import { m } from 'framer-motion';
import { useRemaining } from '../clock';
import { twoDigits } from '../format';
import { Medallion, MEDALLION, Rule } from '../parts';
import type { Snapshot } from '../types';

export function CountdownScreen({ game, opensAt }: { game: Snapshot; opensAt: number }) {
  const seconds = Math.ceil(useRemaining(opensAt) / 1000);
  const shown = Number.isFinite(seconds) && seconds > 0 ? seconds : null;
  return (
    <main className="cupa-countdown">
      <Medallion drawing={MEDALLION.clock} size={96} />
      <p className="cupa-gold">
        Runda {game.round?.number} din {game.round?.total}
      </p>
      <h1>{game.round?.title}</h1>
      <Rule />
      <p>
        <strong>
          INTREBAREA {twoDigits(game.questionIndex)} / {game.total}
        </strong>
      </p>
      <div className="cupa-digit" role="timer" aria-live="assertive">
        {shown && (
          <m.span
            key={shown}
            initial={{ scale: 1.25, opacity: 0.3 }}
            animate={{ scale: 1, opacity: 1 }}
            transition={{ duration: 0.25, ease: 'easeOut' }}
          >
            {shown}
          </m.span>
        )}
      </div>
      <p>Ai 30 de secunde sa raspunzi.</p>
    </main>
  );
}
