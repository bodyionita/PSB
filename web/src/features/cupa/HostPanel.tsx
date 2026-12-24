import { useState } from 'react';
import { cupaApi } from './api';
import { Medallion, MEDALLION, Modal, Notice } from './parts';
import type { Snapshot } from './types';
import { useCommand, type useGame } from './useGame';

/** The host's recovery tool: detach a seat from a lost phone. Answers stay with the seat. */
export function HostPanel({ game, live }: { game: Snapshot; live: ReturnType<typeof useGame> }) {
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<number | null>(null);
  const { run, pending, error } = useCommand(live.apply, live.refetch);
  const seats = game.roster.filter((seat) => seat.state === 'taken');
  const close = () => {
    setOpen(false);
    setChosen(null);
  };

  return (
    <>
      <button type="button" className="cupa-chip" onClick={() => setOpen(true)}>
        Gazda
      </button>
      {open && (
        <Modal title="Telefon schimbat sau pierdut?" onClose={close} locked={pending}>
          <Medallion drawing={MEDALLION.whisper} size={72} />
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
          <button type="button" className="cupa-button cupa-button--quiet" onClick={close}>
            Inchide
          </button>
        </Modal>
      )}
    </>
  );
}
