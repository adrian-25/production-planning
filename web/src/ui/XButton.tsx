/*
 * Kind: UI adapter component (mimics shared-ui XButton)
 * Purpose: the only place a <button> is written. Variants primary / secondary / ghost, a busy state, an optional link form
 *          (href) and a visible "why it is disabled" reason.
 * Used by: every screen and component.
 */
import { useId, type ButtonHTMLAttributes, type ReactNode } from 'react';

export interface XButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> {
  variant?: 'primary' | 'secondary' | 'ghost';
  loading?: boolean;
  /** Renders a link that looks like a button (for downloads and navigation). */
  href?: string;
  /** When set the button is disabled and the reason is shown next to it in plain text. */
  disabledReason?: string;
  'data-testid'?: string;
  children: ReactNode;
}

export function XButton({ variant = 'primary', loading = false, href, disabledReason, children, className, type = 'button', disabled, 'data-testid': testId, ...rest }: XButtonProps) {
  const reasonId = useId();
  const classes = `x-button x-button--${variant}${className ? ` ${className}` : ''}`;
  if (href !== undefined) {
    return (
      <a className={classes} href={href} data-testid={testId}>
        {children}
      </a>
    );
  }
  const isDisabled = Boolean(disabled) || Boolean(disabledReason) || loading;
  return (
    <span className="x-button-wrap">
      <button
        {...rest}
        type={type}
        data-testid={testId}
        className={classes}
        disabled={isDisabled}
        aria-busy={loading || undefined}
        aria-describedby={disabledReason ? reasonId : rest['aria-describedby']}
      >
        {loading ? <span className="x-spinner__dot" aria-hidden="true" /> : null}
        {children}
      </button>
      {disabledReason ? (
        <span id={reasonId} className="x-button-reason">
          {disabledReason}
        </span>
      ) : null}
    </span>
  );
}
