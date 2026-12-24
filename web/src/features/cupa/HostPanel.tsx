import { useState } from 'react';
import { cupaApi } from './api';
import { ConfirmDialog, Medallion, MEDALLION, Modal, Notice } from './parts';
import type { Snapshot } from './types';
import { useCommand, type useGame } from './useGame';

/** The host's recovery tools: free the seat of a lost phone, or start the whole game over. */
export function HostPanel({ game, live }: { game: Snapshot; live: ReturnType<typeof useGame> }) {
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<number | null>(null);
  // Frozen when the dialog opens, so that a retry after a lost response repeats the same reset.
  const [reset, setReset] = useState<{ gameId: string; key: string } | null>(null);
  const { run, pending, error, clearError } = useCommand(live.apply, live.refetch);
  const seats = game.roster.filter((seat) => seat.state === 'taken');
  const close = () => {
    setOpen(false);
    setChosen(null);
    setReset(null);
  };

  return (
    <>
      <button type="button" className="cupa-chip" onClick={() => {
          clearError();
          setOpen(true);
        }}>
        Gazda
      </button>
      {open && reset === null && (
        <Modal title="Panoul gazdei" onClose={close} locked={pending}>
          <Medallion drawing={MEDALLION.whisper} size={72} />
          <h3>Telefon schimbat sau pierdut?</h3>
          <p>
            Eliberezi locul, apoi jucatorul isi alege din nou numele pe telefonul nou. Raspunsurile
            si punctele raman.
          </p>
          <ul className="cupa-list">
            {seats.map((seat) => (
              <li key={seat.seat}>
                <span>
                  {seat.name}
                  <small>{seat.connected ? 'Conectat' : 'Deconectat'}</small>
                </span>
                {chosen === seat.seat ? (
                  <button
                    type="button"
                    className="cupa-chip cupa-chip--strong"
                    disabled={pending}
                    onClick={() =>
                      void run(() => cupaApi.release(game.gameId, seat.seat)).then((done) => {
                        if (done) setChosen(null);
                      })
                    }
                  >
                    Sigur?
                  </button>
                ) : (
                  <button type="button" className="cupa-chip" onClick={() => setChosen(seat.seat)}>
                    Elibereaza
                  </button>
                )}
              </li>
            ))}
          </ul>
          {seats.length === 0 && <p>Niciun alt loc nu este ocupat.</p>}
          {error && <Notice>{error}</Notice>}
          {game.allowedActions.includes('reset') && (
            <>
              <h3>Vrei sa o luati de la capat?</h3>
              <button
                type="button"
                className="cupa-chip"
                disabled={pending}
                onClick={() => {
                  clearError();
                  setReset({ gameId: game.gameId, key: crypto.randomUUID() });
                }}
              >
                Reseteaza partida
              </button>
            </>
          )}
          <button type="button" className="cupa-button cupa-button--quiet" onClick={close}>
            Inchide
          </button>
        </Modal>
      )}
      {open && reset !== null && (
        <ConfirmDialog
          title="Resetezi partida?"
          confirmLabel="Da, o luam de la capat"
          pending={pending}
          error={error}
          onCancel={close}
          onConfirm={() =>
            void run(() => cupaApi.reset(reset.gameId, reset.key)).then((done) => {
              if (done) close();
            })
          }
        >
          <p>
            Toate punctele revin la zero si toti se intorc in sala de asteptare, cu numele deja
            alese. Apoi pornesti din nou de la intrebarea 1.
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}
