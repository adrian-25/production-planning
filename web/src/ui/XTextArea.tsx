/*
 * Kind: UI adapter component (mimics shared-ui XTextArea)
 * Purpose: the only place a <textarea> is written. Labelled, with optional hint and error text.
 * Used by: the assistant composer and the reject / decline dialogs.
 */
import { useId, type TextareaHTMLAttributes } from 'react';

export interface XTextAreaProps extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'id'> {
  label: string;
  id?: string;
  hint?: string;
  error?: string;
  /** Visually hide the label (it stays for screen readers). */
  hideLabel?: boolean;
}

export function XTextArea({ label, id, hint, error, hideLabel = false, className, ...rest }: XTextAreaProps) {
  const autoId = useId();
  const areaId = id ?? autoId;
  const describedBy = [hint ? `${areaId}-hint` : '', error ? `${areaId}-error` : ''].filter(Boolean).join(' ') || undefined;
  return (
    <div className="x-field">
      <label htmlFor={areaId} className={hideLabel ? 'visually-hidden' : undefined}>
        {label}
      </label>
      <textarea {...rest} id={areaId} className={`x-input${className ? ` ${className}` : ''}`} aria-invalid={error ? true : undefined} aria-describedby={describedBy} />
      {hint ? (
        <span id={`${areaId}-hint`} className="x-field__hint">
          {hint}
        </span>
      ) : null}
      {error ? (
        <span id={`${areaId}-error`} className="x-field__error" role="alert">
          {error}
        </span>
      ) : null}
    </div>
  );
}
