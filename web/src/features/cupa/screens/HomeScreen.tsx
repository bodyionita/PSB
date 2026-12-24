import { useState, type FormEvent } from 'react';
import { CupaError, cupaApi } from '../api';
import { Medallion, MEDALLION, Notice, Rule } from '../parts';
import type { Status } from '../types';

export function HomeScreen({
  status,
  offline,
  onEnter,
  onStatus,
}: {
  status: Status | undefined;
  offline: boolean;
  onEnter: () => void;
  onStatus: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const [code, setCode] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending || !code.trim()) return;
    setPending(true);
    setError(null);
    try {
      await cupaApi.enter(code);
      onEnter();
    } catch (failure) {
      setError(failure instanceof CupaError ? failure.message : 'Ceva nu a mers. Mai incearca.');
      onStatus();
    } finally {
      setPending(false);
    }
  };

  return (
    <main className="cupa-page cupa-home">
      <Medallion drawing={MEDALLION.barman} size={184} />
      <h1>Cupa Faraonului</h1>
      <p className="cupa-home__place">Hurghada 2026–2027</p>
      <Rule />
      {offline && !status && <p role="status">Reconectare…</p>}
      {status && !status.enabled && (
        <p role="status">Proba nu este deschisa inca. Pagina se actualizeaza singura.</p>
      )}
      {status?.enabled && !asking && (
        <>
          <button
            type="button"
            className="cupa-button cupa-button--gold cupa-button--big"
            onClick={() => (status.session === 'none' ? setAsking(true) : onEnter())}
          >
            The Price Is Right
            {status.name && <small>Reia ca {status.name}</small>}
          </button>
          <p>30 de secunde pentru fiecare intrebare</p>
        </>
      )}
      {status?.enabled && asking && (
        <form className="cupa-form" onSubmit={(event) => void submit(event)}>
          <label htmlFor="cupa-code">Codul grupului</label>
          <input
            id="cupa-code"
            className="cupa-input"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            maxLength={100}
            autoFocus
          />
          {error && <Notice>{error}</Notice>}
          <button
            type="submit"
            className="cupa-button cupa-button--gold"
            disabled={pending || !code.trim()}
          >
            {pending ? 'Se verifica…' : 'Intra'}
          </button>
        </form>
      )}
    </main>
  );
}
