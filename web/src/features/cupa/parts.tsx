import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from 'react';

/** Reading-order index of each drawing on the 4 × 3 sheet. */
export const MEDALLION = { cocktails: 0, clock: 5, whisper: 7, barman: 8 } as const;

export function Medallion({ drawing, size = 96 }: { drawing: number; size?: number }) {
  const style = {
    '--size': `${size}px`,
    '--sprite-x': `${((drawing % 4) * 100) / 3}%`,
    '--sprite-y': `${Math.floor(drawing / 4) * 50}%`,
  } as CSSProperties;
  return (
    <div className="cupa-medallion" style={style} aria-hidden="true">
      <div />
    </div>
  );
}

export function Rule() {
  return <div className="cupa-rule" aria-hidden="true" />;
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <p className="cupa-notice" role="alert">
      {children}
    </p>
  );
}

const ARM_DELAY_MS = 700;

/**
 * Confirmation of a step that everyone sees. The confirm button sits at the top (the button that
 * opened the dialog is at the bottom), starts disabled, and never receives focus by itself.
 */
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  title: string;
  children?: ReactNode;
  confirmLabel: string;
  pending: boolean;
  error: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setArmed(true), ARM_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <Modal title={title} onClose={onCancel} locked={pending}>
      <button
        type="button"
        className="cupa-button cupa-button--gold"
        disabled={!armed || pending}
        onClick={onConfirm}
      >
        {pending ? 'Se trimite…' : confirmLabel}
      </button>
      {children}
      {error && <Notice>{error}</Notice>}
      <button
        type="button"
        className="cupa-button cupa-button--quiet"
        disabled={pending}
        onClick={onCancel}
      >
        Renunta
      </button>
    </Modal>
  );
}

/** A native modal dialog: focus trap, Escape and Android's Back close it without side effects. */
export function Modal({
  title,
  children,
  locked = false,
  onClose,
}: {
  title: string;
  children: ReactNode;
  locked?: boolean;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    dialog?.querySelector<HTMLElement>('h2')?.focus();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="cupa-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        if (!locked) onClose();
      }}
      onClose={() => {
        // Browsers may close it despite the above (a second Back or Escape): stay in step.
        if (!ref.current || ref.current.open) return;
        if (locked) ref.current.showModal();
        else onClose();
      }}
    >
      <h2 id={titleId} tabIndex={-1}>
        {title}
      </h2>
      {children}
    </dialog>
  );
}
