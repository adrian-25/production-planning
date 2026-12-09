import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AssistantOrb, ORB_STATE_TEXT, orbStateOf } from './AssistantOrb';
import { BotLauncher } from './BotLauncher';

const bot = () => screen.getByRole('button', { name: 'Open assistant' });

describe('BotLauncher', () => {
  it('is a named button that opens the chat when clicked', () => {
    const onOpen = vi.fn();
    render(<BotLauncher onOpen={onOpen} />);
    expect(bot()).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(bot());
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it('moves when dragged and does not open the chat after a drag', () => {
    const onOpen = vi.fn();
    render(<BotLauncher onOpen={onOpen} />);
    fireEvent.pointerDown(bot(), { clientX: 100, clientY: 100, button: 0 });
    fireEvent.pointerMove(bot(), { clientX: 160, clientY: 140 });
    fireEvent.pointerUp(bot(), { clientX: 160, clientY: 140 });
    expect(bot().className).toContain('bot--placed');
    fireEvent.click(bot());
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.click(bot());
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it('treats a tiny movement as a click', () => {
    const onOpen = vi.fn();
    render(<BotLauncher onOpen={onOpen} />);
    fireEvent.pointerDown(bot(), { clientX: 100, clientY: 100, button: 0 });
    fireEvent.pointerMove(bot(), { clientX: 102, clientY: 101 });
    fireEvent.pointerUp(bot(), { clientX: 102, clientY: 101 });
    fireEvent.click(bot());
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it('can be moved with Shift and the arrow keys, and keeps inside the window', () => {
    render(<BotLauncher onOpen={() => undefined} />);
    fireEvent.keyDown(bot(), { key: 'ArrowLeft', shiftKey: true });
    expect(bot().className).toContain('bot--placed');
    const left = parseFloat(bot().style.left);
    expect(left).toBeGreaterThanOrEqual(8);
    for (let i = 0; i < 100; i += 1) fireEvent.keyDown(bot(), { key: 'ArrowRight', shiftKey: true });
    expect(parseFloat(bot().style.left)).toBeLessThanOrEqual(window.innerWidth);
  });

  it('ignores arrow keys without Shift and unrelated keys', () => {
    render(<BotLauncher onOpen={() => undefined} />);
    fireEvent.keyDown(bot(), { key: 'ArrowLeft' });
    fireEvent.keyDown(bot(), { key: 'a', shiftKey: true });
    expect(bot().className).not.toContain('bot--placed');
  });
});

describe('AssistantOrb', () => {
  const user = { id: 1, kind: 'user', text: 'hi' } as const;
  const answer = { id: 2, kind: 'assistant', text: 'hello' } as const;
  const pending = { id: 3, kind: 'approval', approvalId: 'a', approvalKind: 'apply_changes', description: 'd', status: 'pending', by: '', reason: '' } as const;
  const failed = { id: 4, kind: 'notice', tone: 'error', text: 'no' } as const;

  it('maps what the chat is doing to an orb state, with a waiting approval outranking an old error', () => {
    expect(orbStateOf([], false)).toBe('idle');
    expect(orbStateOf([user], true)).toBe('thinking');
    expect(orbStateOf([user, answer], true)).toBe('answering');
    expect(orbStateOf([user, answer, pending], false)).toBe('approval');
    expect(orbStateOf([pending, failed], false)).toBe('approval');
    expect(orbStateOf([user, failed], false)).toBe('error');
    expect(ORB_STATE_TEXT.approval).toBe('Waiting for approval');
  });

  it('is decorative, carries its state and pauses while the tab is hidden', () => {
    const { container } = render(<AssistantOrb state="thinking" />);
    const svg = container.querySelector('svg.orb');
    expect(svg).toHaveAttribute('aria-hidden', 'true');
    expect(svg).toHaveAttribute('data-orb-state', 'thinking');
    expect(svg).not.toHaveClass('orb--paused');
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'));
    });
    expect(container.querySelector('svg.orb')).toHaveClass('orb--paused');
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => false });
  });
});
