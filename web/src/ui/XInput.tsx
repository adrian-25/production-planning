/*
 * Kind: UI adapter component (mimics shared-ui XInput)
 * Purpose: the only place an <input> is written. Always has a visible label; hint and error text are tied to the field.
 *          Checkbox inputs get the label on the right.
 * Used by: every screen with a form.
 */
import { useId, type InputHTMLAttributes } from 'react';

export interface XInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'id'> {
  label: string;
  id?: string;
  hint?: string;
  error?: string;
}

export function XInput({ label, id, hint, error, type = 'text', className, ...rest }: XInputProps) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const hintId = `${inputId}-hint`;
  const errorId = `${inputId}-error`;
  const describedBy = [hint ? hintId : '', error ? errorId : ''].filter(Boolean).join(' ') || undefined;
  const isCheckbox = type === 'checkbox';
  const input = (
    <input {...rest} id={inputId} type={type} className={`x-input${className ? ` ${className}` : ''}`} aria-invalid={error ? true : undefined} aria-describedby={describedBy} />
  );
  return (
    <div className={`x-field${isCheckbox ? ' x-field--checkbox' : ''}`}>
      {isCheckbox ? (
        <>
          {input}
          <label htmlFor={inputId}>{label}</label>
        </>
      ) : (
        <>
          <label htmlFor={inputId}>{label}</label>
          {input}
        </>
      )}
      {hint ? (
        <span id={hintId} className="x-field__hint">
          {hint}
        </span>
      ) : null}
      {error ? (
        <span id={errorId} className="x-field__error" role="alert">
          {error}
        </span>
      ) : null}
    </div>
  );
}
