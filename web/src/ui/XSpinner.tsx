/*
 * Kind: UI adapter component (mimics shared-ui XSpinner)
 * Purpose: a loading indicator with text, announced to screen readers. Used so no screen is ever blank while loading.
 * Used by: every screen and hook consumer that loads data.
 */
export interface XSpinnerProps {
  label?: string;
}

export function XSpinner({ label = 'Loading…' }: XSpinnerProps) {
  return (
    <div className="x-spinner" role="status" aria-live="polite">
      <span className="x-spinner__dot" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}
