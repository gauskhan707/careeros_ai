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
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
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
    const timer = window.setTimeout(() => {
      if (inputLabel) inputRef.current?.focus();
      else btnRef.current?.focus();
    }, 10);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onCancelRef.current();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('keydown', onKey);
    };
  }, [open, inputLabel]);

  if (!open) return null;

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (inputLabel && requireInput && !value.trim()) {
      setValidationErr('Please enter the required confirmation details.');
      return;
    }
    void onConfirm(value.trim(), secondary.trim());
  };

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <h3 id={titleId} className="modal-title">
          {title}
        </h3>
        <p className="modal-desc">{description}</p>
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
            <button type="button" className="btn" onClick={onCancel}>
              {cancelLabel}
            </button>
            <button
              ref={btnRef}
              type="submit"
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
