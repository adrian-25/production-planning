import { afterEach, describe, expect, it, vi } from 'vitest';
import { mockApi, type Handler } from '../test/mockApi';
import { API_BASE, CSRF_HEADER, CSRF_VALUE, detailToMessage, request, setUnauthorizedHandler, streamPost } from './client';
import type { AssistantEvent } from '../lib/sse';

afterEach(() => setUnauthorizedHandler(null));

describe('request: headers and body', () => {
  it('sends GET with same-origin credentials and no CSRF header', async () => {
    const api = mockApi({ 'GET /inputs': { json: [1] } });
    const res = await request('GET', '/inputs');
    expect(res).toEqual({ data: [1], error: null });
    const call = api.calls[0]!;
    expect(call.init.credentials).toBe('same-origin');
    expect(call.headers.get(CSRF_HEADER)).toBeNull();
    expect(String(vi.mocked(fetch).mock.calls[0]?.[0])).toBe(`${API_BASE}/inputs`);
  });

  it('adds X-Requested-With on every non-GET request', async () => {
    const api = mockApi({ 'POST /x': { json: {} }, 'DELETE /y': { json: {} } });
    await request('POST', '/x', { body: { a: 1 } });
    await request('DELETE', '/y');
    expect(api.calls[0]?.headers.get(CSRF_HEADER)).toBe(CSRF_VALUE);
    expect(api.calls[0]?.headers.get('content-type')).toBe('application/json');
    expect(api.calls[0]?.body).toEqual({ a: 1 });
    expect(api.calls[1]?.headers.get(CSRF_HEADER)).toBe(CSRF_VALUE);
    expect(api.calls[1]?.headers.get('content-type')).toBeNull();
    expect(api.calls.every((c) => c.init.credentials === 'same-origin')).toBe(true);
  });

  it('sends multipart bodies without forcing a content type', async () => {
    const api = mockApi({ 'POST /inputs': { json: { path: 'p' } } });
    const form = new FormData();
    form.append('file', new File(['x'], 'a.xlsx'));
    await request('POST', '/inputs', { form });
    expect(api.calls[0]?.headers.get('content-type')).toBeNull();
    expect(api.calls[0]?.init.body).toBe(form);
  });
});

describe('request: 401 handling', () => {
  it('calls the unauthorized handler and returns the API message', async () => {
    mockApi({ 'GET /runs': { status: 401, json: { detail: 'Not signed in' } } });
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    const res = await request('GET', '/runs');
    expect(handler).toHaveBeenCalledTimes(1);
    expect(res.error).toEqual({ status: 401, message: 'Not signed in' });
    expect(res.data).toBeNull();
  });

  it('does not treat a wrong password as an expired session', async () => {
    mockApi({ 'POST /auth/login': { status: 401, json: { detail: 'Invalid credentials' } } });
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    const res = await request('POST', '/auth/login', { body: {}, skipUnauthorized: true });
    expect(handler).not.toHaveBeenCalled();
    expect(res.error?.status).toBe(401);
  });

  it('works without a handler registered', async () => {
    mockApi({ 'GET /runs': { status: 401, json: {} } });
    const res = await request('GET', '/runs');
    expect(res.error?.message).toMatch(/sign in again/i);
  });
});

describe('request: error mapping', () => {
  it('uses the detail string from the API', async () => {
    mockApi({ 'POST /changes/1/apply': { status: 403, json: { detail: 'a change set cannot be approved by the person who requested it' } } });
    const res = await request('POST', '/changes/1/apply', { body: {} });
    expect(res.error).toEqual({ status: 403, message: 'a change set cannot be approved by the person who requested it' });
  });

  it('joins validation errors (422) into readable text', async () => {
    mockApi({ 'POST /runs/sheet': { status: 422, json: { detail: [{ loc: ['body', 'limit'], msg: 'Input should be greater than or equal to 1' }, { msg: 'extra' }, 'junk'] } } });
    const res = await request('POST', '/runs/sheet', { body: {} });
    expect(res.error?.message).toBe('limit: Input should be greater than or equal to 1; extra');
  });

  it.each([
    [403, /permission/i],
    [404, /not found/i],
    [429, /too many/i],
    [500, /server had a problem/i],
    [418, /\(418\)/],
  ])('falls back to a plain message for status %i', async (status, pattern) => {
    mockApi({ 'GET /x': { status, text: 'not json' } });
    const res = await request('GET', '/x');
    expect(res.error?.message).toMatch(pattern);
  });

  it('reports a network failure', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('failed'); }));
    const res = await request('GET', '/x');
    expect(res.error).toMatchObject({ status: 0 });
    expect(res.error?.message).toMatch(/cannot reach the server/i);
  });

  it('reports a success answer that is not JSON', async () => {
    mockApi({ 'GET /x': { text: '<html>' } });
    const res = await request('GET', '/x');
    expect(res.error?.message).toMatch(/could not be read/i);
  });

  it('ignores a detail that is neither text nor a list', async () => {
    mockApi({ 'GET /x': { status: 400, json: { detail: { odd: true } } }, 'GET /y': { status: 400, json: [1] }, 'GET /z': { status: 400, json: { detail: [] } } });
    expect((await request('GET', '/x')).error?.message).toMatch(/\(400\)/);
    expect((await request('GET', '/y')).error?.message).toMatch(/\(400\)/);
    expect((await request('GET', '/z')).error?.message).toMatch(/\(400\)/);
  });

  it('detailToMessage handles blanks', () => {
    expect(detailToMessage('  ')).toBeNull();
    expect(detailToMessage(undefined)).toBeNull();
  });
});

describe('streamPost', () => {
  const run = async (reply: Handler) => {
    const api = mockApi({ 'POST /assistant/sessions/s1/messages': reply });
    const events: AssistantEvent[] = [];
    const res = await streamPost('/assistant/sessions/s1/messages', { text: 'hi' }, { onEvent: (e) => events.push(e) });
    return { api, events, res };
  };

  it('sends the CSRF header and parses events split across chunks', async () => {
    const { api, events, res } = await run({
      stream: ['event: tool\ndata: {"name":"query_output","inp', 'ut":"x"}\n\nevent: text\ndata: {"text":"Hel', 'lo"}\n\nevent: text\ndata: {"text":"!"}\n\nevent: end\ndata: {}\n\n'],
    });
    expect(res).toEqual({ data: null, error: null });
    expect(events.map((e) => e.type)).toEqual(['tool', 'text', 'text', 'end']);
    expect(events[1]).toEqual({ type: 'text', text: 'Hello' });
    expect(api.calls[0]?.headers.get(CSRF_HEADER)).toBe(CSRF_VALUE);
    expect(api.calls[0]?.headers.get('accept')).toBe('text/event-stream');
    expect(api.calls[0]?.init.credentials).toBe('same-origin');
  });

  it('delivers an error event to the caller', async () => {
    const { events } = await run({ stream: ['event: error\ndata: {"type":"error","message":"model not available"}\n\nevent: end\ndata: {}\n\n'] });
    expect(events[0]).toEqual({ type: 'error', message: 'model not available' });
  });

  it('maps a refusal before the stream opens and handles 401', async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    const { res, events } = await run({ status: 401, json: { detail: 'Not signed in' } });
    expect(res.error?.message).toBe('Not signed in');
    expect(handler).toHaveBeenCalled();
    expect(events).toEqual([]);
    const { res: r404 } = await run({ status: 404, json: { detail: 'unknown session' } });
    expect(r404.error?.message).toBe('unknown session');
  });

  it('reports a network failure and a stream that breaks', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('down'); }));
    const down = await streamPost('/x', {}, { onEvent: () => undefined });
    expect(down.error?.status).toBe(0);

    const broken = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(new TextEncoder().encode('event: text\ndata: {"text":"a"}\n\n'));
        c.error(new Error('reset'));
      },
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response(broken, { status: 200 })));
    const res = await streamPost('/x', {}, { onEvent: () => undefined });
    expect(res.error?.message).toMatch(/connection to the assistant was lost/i);
  });

  it('reports an answer with no body', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })));
    const res = await streamPost('/x', {}, { onEvent: () => undefined });
    expect(res.error?.message).toMatch(/no answer/i);
  });
});
