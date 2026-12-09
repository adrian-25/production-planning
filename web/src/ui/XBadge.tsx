/*
 * Kind: UI adapter component (mimics shared-ui XBadge)
 * Purpose: a status label. Green, amber and red are used here and nowhere else; the text always says the state
 *          and a symbol repeats it, so colour is never the only signal.
 * Used by: status columns, role and mode markers, the SYNTHETIC and Preview markers.
 */
import type { ReactNode } from 'react';

export type BadgeTone = 'success' | 'warning' | 'danger' | 'neutral';

const SYMBOL: Record<BadgeTone, string> = { success: '✓', warning: '!', danger: '✕', neutral: '' };

export interface XBadgeProps {
  tone?: BadgeTone;
  children: ReactNode;
  'data-testid'?: string;
}

export function XBadge({ tone = 'neutral', children, 'data-testid': testId }: XBadgeProps) {
  return (
    <span className={`x-badge x-badge--${tone}`} data-testid={testId}>
      {SYMBOL[tone] ? (
        <span aria-hidden="true" className="x-badge__symbol">
          {SYMBOL[tone]}
        </span>
      ) : null}
      {children}
    </span>
  );
}
