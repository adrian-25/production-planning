/*
 * Kind: UI adapter component (mimics shared-ui XPageTitle)
 * Purpose: the single h1 of a screen, in the title font, with an optional subtitle line.
 * Used by: every screen.
 */
import type { ReactNode } from 'react';

export interface XPageTitleProps {
  title: string;
  subtitle?: ReactNode;
}

export function XPageTitle({ title, subtitle }: XPageTitleProps) {
  return (
    <header className="x-page-title">
      <h1 className="x-page-title__h1">{title}</h1>
      {subtitle ? <p className="x-page-title__sub">{subtitle}</p> : null}
    </header>
  );
}
