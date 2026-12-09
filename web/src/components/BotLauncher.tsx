/*
 * Kind: component
 * Purpose: the closed state of the assistant: a small black circle holding the assistant orb that floats at the bottom right, can be dragged anywhere on screen
 *          (mouse, touch or arrow keys) and opens the chat when clicked, tapped or activated with Enter or Space. A drag never opens the chat.
 *          The orb drifts slowly; the motion stops when the user prefers reduced motion. Black and white only.
 * Used by: AssistantSidebar.
 */
import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { XIconButton } from '../ui';
import { AssistantOrb, type OrbState } from './AssistantOrb';

const SIZE = 52;
const MARGIN = 8;
const DRAG_THRESHOLD = 5;
const STEP = 24;

interface Pos {
  x: number;
  y: number;
}

function clamp(p: Pos): Pos {
  const maxX = Math.max(MARGIN, window.innerWidth - SIZE - MARGIN);
  const maxY = Math.max(MARGIN, window.innerHeight - SIZE - MARGIN);
  return { x: Math.min(Math.max(MARGIN, p.x), maxX), y: Math.min(Math.max(MARGIN, p.y), maxY) };
}

export function BotLauncher({ onOpen, state = 'idle' }: { onOpen: () => void; state?: OrbState }) {
  const [pos, setPos] = useState<Pos | null>(null); // null = the default corner (bottom right, set in CSS)
  const [dragging, setDragging] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  const drag = useRef<{ startX: number; startY: number; originX: number; originY: number; moved: boolean } | null>(null);
  const suppressClick = useRef(false);

  const onPointerDown = (e: PointerEvent<HTMLButtonElement>) => {
    if (e.button !== undefined && e.button > 0) return;
    const rect = ref.current?.getBoundingClientRect();
    drag.current = { startX: e.clientX, startY: e.clientY, originX: rect?.left ?? 0, originY: rect?.top ?? 0, moved: false };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };

  const onPointerMove = (e: PointerEvent<HTMLButtonElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    if (!d.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
    d.moved = true;
    setDragging(true);
    setPos(clamp({ x: d.originX + dx, y: d.originY + dy }));
  };

  const endDrag = (e: PointerEvent<HTMLButtonElement>) => {
    const d = drag.current;
    drag.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    if (d?.moved) suppressClick.current = true;
    setDragging(false);
  };

  const onClick = () => {
    if (suppressClick.current) {
      suppressClick.current = false;
      return;
    }
    onOpen();
  };

  // Keyboard users can move the bot with Shift + arrow keys; Enter and Space open the chat (native button behaviour).
  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (!e.shiftKey) return;
    const delta: Record<string, Pos> = { ArrowLeft: { x: -STEP, y: 0 }, ArrowRight: { x: STEP, y: 0 }, ArrowUp: { x: 0, y: -STEP }, ArrowDown: { x: 0, y: STEP } };
    const step = delta[e.key];
    if (!step) return;
    e.preventDefault();
    const rect = ref.current?.getBoundingClientRect();
    const from = pos ?? { x: rect?.left ?? 0, y: rect?.top ?? 0 };
    setPos(clamp({ x: from.x + step.x, y: from.y + step.y }));
  };

  return (
    <div className="assistant assistant--closed">
      <XIconButton
        ref={ref}
        className={`bot${dragging ? ' bot--dragging' : ''}${pos ? ' bot--placed' : ''}`}
        style={pos ? { left: pos.x, top: pos.y } : undefined}
        aria-label="Open assistant"
        aria-expanded={false}
        title="Chat with the assistant (drag to move)"
        data-testid="assistant-open"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onClick={onClick}
        onKeyDown={onKeyDown}
      >
        <AssistantOrb state={state} size={SIZE - 8} />
      </XIconButton>
    </div>
  );
}
