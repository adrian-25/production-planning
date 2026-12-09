/*
 * Kind: UI adapter component (mimics shared-ui XTabs)
 * Purpose: accessible tabs (roving tabindex, arrow keys, Home and End). Only the active panel is rendered.
 * Used by: Inputs screen (check results) and anywhere several views share one area.
 */
import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';

export interface XTab {
  id: string;
  label: string;
  content: ReactNode;
}

export interface XTabsProps {
  tabs: XTab[];
  /** Accessible name of the tab list. */
  label: string;
  initialId?: string;
}

export function XTabs({ tabs, label, initialId }: XTabsProps) {
  const base = useId();
  const [activeId, setActiveId] = useState(initialId ?? tabs[0]?.id ?? '');
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const activeIndex = Math.max(0, tabs.findIndex((t) => t.id === activeId));

  const move = (index: number) => {
    const target = tabs[(index + tabs.length) % tabs.length];
    if (!target) return;
    setActiveId(target.id);
    refs.current[target.id]?.focus();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowRight') move(activeIndex + 1);
    else if (e.key === 'ArrowLeft') move(activeIndex - 1);
    else if (e.key === 'Home') move(0);
    else if (e.key === 'End') move(tabs.length - 1);
    else return;
    e.preventDefault();
  };

  const active = tabs[activeIndex];
  return (
    <div className="x-tabs">
      {/* eslint-disable-next-line jsx-a11y/interactive-supports-focus */}
      <div role="tablist" aria-label={label} className="x-tabs__list" onKeyDown={onKeyDown}>
        {tabs.map((t) => (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[t.id] = el;
            }}
            type="button"
            role="tab"
            id={`${base}-tab-${t.id}`}
            aria-selected={t.id === active?.id}
            aria-controls={`${base}-panel-${t.id}`}
            tabIndex={t.id === active?.id ? 0 : -1}
            className="x-tabs__tab"
            onClick={() => setActiveId(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>
      {active ? (
        <div role="tabpanel" id={`${base}-panel-${active.id}`} aria-labelledby={`${base}-tab-${active.id}`} className="x-tabs__panel" tabIndex={0}>
          {active.content}
        </div>
      ) : null}
    </div>
  );
}
