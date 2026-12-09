/*
 * Kind: UI adapter component (mimics shared-ui XSelect)
 * Purpose: the only place a <select> is written. Labelled, with an options array instead of children.
 * Used by: screens that pick an input, a run, a mode or a sheet.
 */
import { useId, type SelectHTMLAttributes } from 'react';

export interface XSelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface XSelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'id' | 'children'> {
  label: string;
  options: XSelectOption[];
  id?: string;
  /** Text of an empty first option (for example "Choose a run"). */
  placeholder?: string;
  hint?: string;
}

export function XSelect({ label, options, id, placeholder, hint, className, ...rest }: XSelectProps) {
  const autoId = useId();
  const selectId = id ?? autoId;
  return (
    <div className="x-field">
      <label htmlFor={selectId}>{label}</label>
      <select {...rest} id={selectId} className={`x-input${className ? ` ${className}` : ''}`} aria-describedby={hint ? `${selectId}-hint` : undefined}>
        {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
      {hint ? (
        <span id={`${selectId}-hint`} className="x-field__hint">
          {hint}
        </span>
      ) : null}
    </div>
  );
}
