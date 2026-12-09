import { describe, expect, it } from 'vitest';
import { createSseParser, toAssistantEvent, type SseMessage } from './sse';

function collect(chunks: string[], flush = true): SseMessage[] {
  const out: SseMessage[] = [];
  const p = createSseParser((m) => out.push(m));
  chunks.forEach((c) => p.push(c));
  if (flush) p.flush();
  return out;
}

describe('SSE parser', () => {
  it('parses one event', () => {
    expect(collect(['event: text\ndata: {"text":"hi"}\n\n'])).toEqual([{ event: 'text', data: '{"text":"hi"}' }]);
  });

  it('parses several events that arrive in one chunk', () => {
    const out = collect(['event: tool\ndata: {"name":"a"}\n\nevent: text\ndata: {"text":"b"}\n\nevent: end\ndata: {}\n\n']);
    expect(out.map((m) => m.event)).toEqual(['tool', 'text', 'end']);
  });

  it('parses events split at any byte position', () => {
    const raw = 'event: text\r\ndata: {"text":"hello world"}\r\n\r\nevent: end\r\ndata: {}\r\n\r\n';
    for (let cut = 1; cut < raw.length; cut++) {
      const out = collect([raw.slice(0, cut), raw.slice(cut)]);
      expect(out).toEqual([
        { event: 'text', data: '{"text":"hello world"}' },
        { event: 'end', data: '{}' },
      ]);
    }
  });

  it('handles a CRLF split between two chunks', () => {
    expect(collect(['event: text\r', '\ndata: {}\r', '\n\r', '\n'])).toEqual([{ event: 'text', data: '{}' }]);
  });

  it('joins multi-line data, ignores comments and defaults the event name', () => {
    expect(collect([': ping\n', 'data: a\ndata: b\n\n'])).toEqual([{ event: 'message', data: 'a\nb' }]);
  });

  it('handles fields without a value and without a space after the colon', () => {
    expect(collect(['event:x\ndata\n\n'])).toEqual([{ event: 'x', data: '' }]);
  });

  it('flushes a final event that has no blank line', () => {
    expect(collect(['event: end\ndata: {}'], true)).toEqual([{ event: 'end', data: '{}' }]);
    expect(collect(['event: end\ndata: {}'], false)).toEqual([]);
  });

  it('flush with nothing pending does nothing', () => {
    expect(collect([])).toEqual([]);
  });
});

describe('assistant events', () => {
  const ev = (event: string, data: unknown) => toAssistantEvent({ event, data: typeof data === 'string' ? data : JSON.stringify(data) });

  it('maps each documented event', () => {
    expect(ev('text', { type: 'text', text: 'hi' })).toEqual({ type: 'text', text: 'hi' });
    expect(ev('tool', { name: 'query_output', input: { sheet: 'x' } })).toEqual({ type: 'tool', name: 'query_output', input: { sheet: 'x' } });
    expect(ev('approval_requested', { id: '1', kind: 'run_solver', description: 'd' })).toEqual({ type: 'approval_requested', id: '1', kind: 'run_solver', description: 'd' });
    expect(ev('approval_decided', { id: '1', approved: true, by: 'p', reason: '' })).toEqual({ type: 'approval_decided', id: '1', approved: true, by: 'p', reason: '' });
    expect(ev('done', { turns: 3, cost_usd: 0.1, is_error: false, error: null })).toEqual({ type: 'done', turns: 3, cost_usd: 0.1, is_error: false, error: null });
    expect(ev('end', '{}')).toEqual({ type: 'end' });
  });

  it('turns an error event into an error with its message', () => {
    expect(ev('error', { message: 'boom' })).toEqual({ type: 'error', message: 'boom' });
    expect(ev('error', {})).toEqual({ type: 'error', message: 'The assistant reported an error.' });
  });

  it('fills defaults for sparse payloads', () => {
    expect(ev('tool', {})).toEqual({ type: 'tool', name: 'tool', input: undefined });
    expect(ev('done', { is_error: true, error: 'x' })).toEqual({ type: 'done', turns: null, cost_usd: null, is_error: true, error: 'x' });
    expect(ev('text', [])).toEqual({ type: 'text', text: '' });
    expect(toAssistantEvent({ event: 'text', data: '' })).toEqual({ type: 'text', text: '' });
  });

  it('never throws on bad JSON or unknown events', () => {
    expect(ev('text', '{not json').type).toBe('error');
    expect(ev('weird', {})).toMatchObject({ type: 'error' });
  });
});
