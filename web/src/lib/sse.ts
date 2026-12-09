/*
 * Kind: library (parser)
 * Purpose: incremental Server-Sent Events parser for a fetch + ReadableStream body (EventSource cannot POST).
 *          Handles chunks that split anywhere, several events in one chunk, CRLF or LF line ends and comment lines.
 * Used by: api/client (assistant stream).
 */

export interface SseMessage {
  event: string;
  data: string;
}

export interface SseParser {
  push: (chunk: string) => void;
  flush: () => void;
}

export function createSseParser(onMessage: (m: SseMessage) => void): SseParser {
  let buffer = '';
  let event = '';
  let data: string[] = [];

  const dispatch = () => {
    if (data.length > 0 || event !== '') {
      onMessage({ event: event || 'message', data: data.join('\n') });
    }
    event = '';
    data = [];
  };

  const handleLine = (line: string) => {
    if (line === '') {
      dispatch();
      return;
    }
    if (line.startsWith(':')) return;
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') event = value;
    else if (field === 'data') data.push(value);
  };

  return {
    push(chunk: string) {
      buffer += chunk;
      // A "\r" at the very end may be the first half of a CRLF split across chunks: hold it back until the next push.
      const held = buffer.endsWith('\r') ? '\r' : '';
      const lines = buffer.slice(0, buffer.length - held.length).split(/\r\n|\n|\r/);
      buffer = (lines.pop() ?? '') + held;
      lines.forEach(handleLine);
    },
    flush() {
      if (buffer !== '') handleLine(buffer.replace(/\r$/, ''));
      buffer = '';
      dispatch();
    },
  };
}

export type AssistantEvent =
  | { type: 'text'; text: string }
  | { type: 'tool'; name: string; input: unknown }
  | { type: 'navigate'; url: string; screen: string }
  | { type: 'artifact'; name: string; title: string; rows: number }
  | { type: 'approval_requested'; id: string; kind: string; description: string }
  | { type: 'approval_decided'; id: string; approved: boolean; by: string; reason: string }
  | { type: 'done'; turns: number | null; cost_usd: number | null; is_error: boolean; error: string | null }
  | { type: 'error'; message: string }
  | { type: 'end' };

function str(v: unknown, fallback = ''): string {
  return typeof v === 'string' ? v : fallback;
}

/** Turns one raw SSE message into a typed assistant event. Unknown or malformed events become an error event, never a crash. */
export function toAssistantEvent(m: SseMessage): AssistantEvent {
  if (m.event === 'end') return { type: 'end' };
  let payload: Record<string, unknown>;
  try {
    const parsed: unknown = JSON.parse(m.data || '{}');
    payload = typeof parsed === 'object' && parsed !== null ? (parsed as Record<string, unknown>) : {};
  } catch {
    return { type: 'error', message: 'The assistant sent a message that could not be read.' };
  }
  switch (m.event) {
    case 'text':
      return { type: 'text', text: str(payload.text) };
    case 'tool':
      return { type: 'tool', name: str(payload.name, 'tool'), input: payload.input };
    case 'navigate':
      return { type: 'navigate', url: str(payload.url), screen: str(payload.screen) };
    case 'artifact':
      return { type: 'artifact', name: str(payload.name), title: str(payload.title, 'Excel file'), rows: typeof payload.rows === 'number' ? payload.rows : 0 };
    case 'approval_requested':
      return { type: 'approval_requested', id: str(payload.id), kind: str(payload.kind), description: str(payload.description) };
    case 'approval_decided':
      return { type: 'approval_decided', id: str(payload.id), approved: payload.approved === true, by: str(payload.by), reason: str(payload.reason) };
    case 'done':
      return {
        type: 'done',
        turns: typeof payload.turns === 'number' ? payload.turns : null,
        cost_usd: typeof payload.cost_usd === 'number' ? payload.cost_usd : null,
        is_error: payload.is_error === true,
        error: typeof payload.error === 'string' ? payload.error : null,
      };
    case 'error':
      return { type: 'error', message: str(payload.message, 'The assistant reported an error.') };
    default:
      return { type: 'error', message: `The assistant sent an unknown message type (${m.event}).` };
  }
}
