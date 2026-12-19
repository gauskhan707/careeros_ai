import React, { useEffect, useId, useRef, useState } from 'react';

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: 'primary' | 'danger';
  inputLabel?: string;
  inputPlaceholder?: string;
  requireInput?: boolean;
  secondaryInputLabel?: string;
  secondaryInputPlaceholder?: string;
  onConfirm: (inputValue: string, secondaryValue: string) => void | Promise<void>;
  onCancel: () => void;
}

export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  tone = 'primary',
  inputLabel,
  inputPlaceholder,
  requireInput = false,
  secondaryInputLabel,
  secondaryInputPlaceholder,
  onConfirm,
  onCancel,
}) => {
  const titleId = useId();
  const descriptionId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const pendingRef = useRef(false);
  const [pending, setPending] = useState(false);
  const onCancelRef = useRef(onCancel);
  onCancelRef.current = onCancel;
  const [value, setValue] = useState('');
  const [secondary, setSecondary] = useState('');
  const [validationErr, setValidationErr] = useState('');

  useEffect(() => {
    if (!open) {
      setValue('');
      setSecondary('');
      setValidationErr('');
      return;
    }
    const previous = document.activeElement;
    const initial = inputLabel ? inputRef : tone === 'danger' ? cancelRef : btnRef;
    initial.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        if (!pendingRef.current) onCancelRef.current();
      }
      if (e.key === 'Tab') {
        const controls = dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), textarea:not([disabled])',
        );
        if (!controls?.length) {
          e.preventDefault();
          return;
        }
        const first = controls[0], last = controls[controls.length - 1];
        if (!dialogRef.current?.contains(document.activeElement) ||
            document.activeElement === (e.shiftKey ? first : last)) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, [open, inputLabel, tone]);

  if (!open) return null;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pendingRef.current) return;
    if (inputLabel && requireInput && !value.trim()) {
      setValidationErr('Please enter the required confirmation details.');
      return;
    }
    pendingRef.current = true;
    setPending(true);
    try {
      await onConfirm(value.trim(), secondary.trim());
    } catch {
      setValidationErr('The action could not be confirmed. Check its status before retrying.');
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (!pendingRef.current && e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        aria-busy={pending}
      >
        <h3 id={titleId} className="modal-title">
          {title}
        </h3>
        <p className="modal-desc" id={descriptionId}>{description}</p>
        <form onSubmit={submit} style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          {inputLabel && (
            <label className="field">
              {inputLabel}
              <textarea
                ref={inputRef}
                rows={3}
                value={value}
                placeholder={inputPlaceholder}
                onChange={(e) => {
                  setValue(e.target.value);
                  if (validationErr) setValidationErr('');
                }}
              />
            </label>
          )}
          {secondaryInputLabel && (
            <label className="field">
              {secondaryInputLabel}
              <input
                value={secondary}
                placeholder={secondaryInputPlaceholder}
                onChange={(e) => setSecondary(e.target.value)}
              />
            </label>
          )}
          {validationErr && (
            <div className="banner banner-error" role="alert">
              {validationErr}
            </div>
          )}
          <div className="modal-actions">
            <button ref={cancelRef} type="button" className="btn" onClick={onCancel} disabled={pending}>
              {cancelLabel}
            </button>
            <button
              ref={btnRef}
              type="submit"
              disabled={pending}
              className={`btn ${tone === 'danger' ? 'btn-danger' : 'btn-primary'}`}
            >
              {confirmLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
