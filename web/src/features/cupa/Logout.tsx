import { useState } from 'react';
import { CupaError, cupaApi } from './api';
import { ConfirmDialog } from './parts';
import type { Snapshot, Status } from './types';

/** Leave the quiz on this phone, in any phase: the name becomes free and the session ends. */
export function Logout({
  game,
  onDone,
}: {
  game: Snapshot | undefined;
  onDone: (status: Status) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const me = game?.me;
  const playing = me?.inLot && game?.phase !== 'LOBBY' && game?.phase !== 'FINISHED';

  const confirm = async () => {
    setPending(true);
    setError(null);
    try {
      onDone(await cupaApi.logout());
    } catch (failure) {
      setError(failure instanceof CupaError ? failure.message : 'Ceva nu a mers. Mai incearca.');
      setPending(false);
    }
  };

  return (
    <>
      <button
        type="button"
        className="cupa-chip cupa-chip--plain"
        onClick={() => {
          setError(null);
          setOpen(true);
        }}
      >
        Iesi
      </button>
      {open && (
        <ConfirmDialog
          title="Iesi din joc?"
          confirmLabel="Da, ies"
          pending={pending}
          error={error}
          onCancel={() => setOpen(false)}
          onConfirm={() => void confirm()}
        >
          <p>
            {me && `Numele ${me.name} devine liber. `}
            Ca sa revii, ai nevoie de codul grupului{me?.isHost && ' si de codul de gazda'}.
          </p>
          {playing && (
            <p>
              Raspunsurile si punctele raman, dar partida continua fara tine.
              {me.isHost && ' Pana revii, nimeni nu poate porni intrebarea urmatoare.'}
            </p>
          )}
        </ConfirmDialog>
      )}
    </>
  );
}
