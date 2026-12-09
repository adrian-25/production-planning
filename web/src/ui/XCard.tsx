/*
 * Kind: UI adapter component (mimics shared-ui XCard)
 * Purpose: a titled panel (white, thin grey border) with an optional actions area.
 * Used by: every screen.
 */
import { useId, type ReactNode } from 'react';

export interface XCardProps {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  /** Heading level of the title (2 by default). */
  level?: 2 | 3 | 4;
  className?: string;
  'data-testid'?: string;
}

export function XCard({ title, actions, children, level = 2, className, 'data-testid': testId }: XCardProps) {
  const titleId = useId();
  const Heading = `h${level}` as 'h2' | 'h3' | 'h4';
  return (
    <section className={`x-card${className ? ` ${className}` : ''}`} aria-labelledby={title ? titleId : undefined} data-testid={testId}>
      {title || actions ? (
        <header className="x-card__header">
          {title ? (
            <Heading id={titleId} className="x-card__title">
              {title}
            </Heading>
          ) : null}
          {actions ? <div className="x-card__actions">{actions}</div> : null}
        </header>
      ) : null}
      <div className="x-card__body">{children}</div>
    </section>
  );
}
