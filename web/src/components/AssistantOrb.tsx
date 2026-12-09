/*
 * Kind: component
 * Purpose: the assistant's mark and state indicator: a glowing orb of thin white and grey lines, pure SVG, no library. The same orb
 *          moves differently per state: idle (slow drift), thinking (faster swirl), answering (steady swirl), waiting for approval
 *          (steady pulse), error (calm and still). Motion pauses when the browser tab is hidden and is replaced by a still orb for
 *          users who prefer reduced motion (CSS). Always decorative: the state is also written as text next to it.
 * Used by: AssistantSidebar (header and empty state), BotLauncher.
 */
import { useEffect, useState } from 'react';
import type { ChatItem } from '../hooks/useAssistant';

export type OrbState = 'idle' | 'thinking' | 'answering' | 'approval' | 'error';

/** What the orb shows, from what the chat is doing. Waiting for a person outranks a past error. */
export function orbStateOf(items: ChatItem[], busy: boolean): OrbState {
  const last = items[items.length - 1];
  if (busy) return last?.kind === 'assistant' ? 'answering' : 'thinking';
  if (items.some((i) => i.kind === 'approval' && i.status === 'pending')) return 'approval';
  if (last?.kind === 'notice' && last.tone === 'error') return 'error';
  return 'idle';
}

export const ORB_STATE_TEXT: Record<OrbState, string> = {
  idle: 'Ready',
  thinking: 'Thinking',
  answering: 'Answering',
  approval: 'Waiting for approval',
  error: 'Something went wrong',
};

// Each ring is a thin ellipse tilted by `angle`; its height breathes between two scales so the set reads as a turning, flowing sphere.
const RINGS = [
  { angle: 0, a: 1, b: 0.3, dim: false },
  { angle: 30, a: 0.4, b: 0.95, dim: true },
  { angle: 60, a: 0.9, b: 0.25, dim: false },
  { angle: 90, a: 0.3, b: 0.85, dim: true },
  { angle: 120, a: 1, b: 0.4, dim: false },
  { angle: 150, a: 0.5, b: 0.9, dim: true },
] as const;

/** True while the browser tab is hidden, so background animation can pause. */
export function usePageHidden(): boolean {
  const [hidden, setHidden] = useState(() => typeof document !== 'undefined' && document.hidden);
  useEffect(() => {
    const onChange = () => setHidden(document.hidden);
    document.addEventListener('visibilitychange', onChange);
    return () => document.removeEventListener('visibilitychange', onChange);
  }, []);
  return hidden;
}

export function AssistantOrb({ state = 'idle', size = 40, className = '' }: { state?: OrbState; size?: number; className?: string }) {
  const hidden = usePageHidden();

  return (
    <svg
      className={`orb orb--${state}${hidden ? ' orb--paused' : ''} ${className}`.trim()}
      viewBox="0 0 100 100"
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
      data-orb-state={state}
    >
      <circle className="orb__core" cx="50" cy="50" r="9" />
      <g className="orb__spin">
        {RINGS.map((r, i) => (
          <g key={r.angle} transform={`rotate(${r.angle} 50 50)`}>
            <ellipse
              className={`orb__ring${r.dim ? ' orb__ring--dim' : ''}`}
              cx="50"
              cy="50"
              rx="43"
              ry="43"
              style={{ ['--tilt-a' as string]: r.a, ['--tilt-b' as string]: r.b, animationDelay: `${-i * 1.5}s` }}
            />
          </g>
        ))}
      </g>
    </svg>
  );
}
