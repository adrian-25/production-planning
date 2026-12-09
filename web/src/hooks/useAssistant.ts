/*
 * Kind: hook
 * Purpose: the assistant conversation. Creates a session the first time a message is sent, streams the reply (Server-Sent Events over a
 *          POST), turns each event into a chat item (text, tool chip, approval card, notice), and closes the session on "New chat".
 * Used by: AssistantSidebar.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api/endpoints';
import type { PageContext } from '../api/types';
import type { AssistantEvent } from '../lib/sse';
import { useToast } from '../ui';

export type ChatItem =
  | { id: number; kind: 'user'; text: string }
  | { id: number; kind: 'assistant'; text: string }
  | { id: number; kind: 'tool'; name: string; input: unknown }
  | { id: number; kind: 'artifact'; name: string; title: string; rows: number }
  | { id: number; kind: 'opened'; url: string }
  | { id: number; kind: 'approval'; approvalId: string; approvalKind: string; description: string; status: 'pending' | 'approved' | 'declined'; by: string; reason: string }
  | { id: number; kind: 'notice'; tone: 'info' | 'error'; text: string };

export interface AssistantApi {
  items: ChatItem[];
  busy: boolean;
  /** Input file of the open session (from the API), or null before the first message. */
  sessionInput: string | null;
  /** page: where the user is right now; the API passes it to the assistant as context. */
  send: (text: string, page?: PageContext) => Promise<void>;
  /** Close the session on the server and clear the chat. */
  newChat: () => Promise<void>;
}

export function useAssistant(selectedInput: string | null, onNavigate?: (url: string) => boolean): AssistantApi {
  const toast = useToast();
  const [items, setItems] = useState<ChatItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [sessionInput, setSessionInput] = useState<string | null>(null);
  const sessionId = useRef<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const nextId = useRef(1);

  const push = useCallback((make: (id: number) => ChatItem) => {
    const id = nextId.current++;
    setItems((all) => [...all, make(id)]);
  }, []);

  const handleEvent = useCallback(
    (ev: AssistantEvent) => {
      switch (ev.type) {
        case 'text':
          setItems((all) => {
            const last = all[all.length - 1];
            if (last && last.kind === 'assistant') return [...all.slice(0, -1), { ...last, text: `${last.text}\n\n${ev.text}` }];
            return [...all, { id: nextId.current++, kind: 'assistant', text: ev.text }];
          });
          break;
        case 'tool':
          push((id) => ({ id, kind: 'tool', name: ev.name, input: ev.input }));
          break;
        case 'navigate':
          if (onNavigate?.(ev.url)) push((id) => ({ id, kind: 'opened', url: ev.url }));
          break;
        case 'artifact':
          push((id) => ({ id, kind: 'artifact', name: ev.name, title: ev.title, rows: ev.rows }));
          break;
        case 'approval_requested':
          setItems((all) =>
            all.some((i) => i.kind === 'approval' && i.approvalId === ev.id)
              ? all
              : [...all, { id: nextId.current++, kind: 'approval', approvalId: ev.id, approvalKind: ev.kind, description: ev.description, status: 'pending', by: '', reason: '' }],
          );
          break;
        case 'approval_decided':
          setItems((all) => all.map((i) => (i.kind === 'approval' && i.approvalId === ev.id ? { ...i, status: ev.approved ? 'approved' : 'declined', by: ev.by, reason: ev.reason } : i)));
          break;
        case 'done':
          if (ev.is_error) push((id) => ({ id, kind: 'notice', tone: 'error', text: ev.error ?? 'The assistant could not finish this answer.' }));
          // A successful answer ends quietly: the working (tool calls, step count) is in the audit log, not in the chat.
          break;
        case 'error':
          push((id) => ({ id, kind: 'notice', tone: 'error', text: ev.message }));
          break;
        case 'end':
          break;
      }
    },
    [push, onNavigate],
  );

  const send = useCallback(
    async (text: string, page?: PageContext) => {
      const trimmed = text.trim();
      if (!trimmed || busy) return;
      setBusy(true);
      push((id) => ({ id, kind: 'user', text: trimmed }));
      const fail = (message: string) => {
        push((id) => ({ id, kind: 'notice', tone: 'error', text: message }));
        toast.error(message);
      };
      if (!sessionId.current) {
        const created = await api.createAssistantSession(selectedInput);
        if (!created.data) {
          fail(created.error?.message ?? 'Could not start the assistant.');
          setBusy(false);
          return;
        }
        sessionId.current = created.data.id;
        setSessionInput(created.data.input_path);
      }
      const controller = new AbortController();
      abort.current = controller;
      const res = await api.sendAssistantMessage(sessionId.current, trimmed, { onEvent: handleEvent, signal: controller.signal }, page);
      if (res.error && !controller.signal.aborted) {
        fail(res.error.message);
        if (res.error.status === 404) {
          sessionId.current = null; // the server forgot this session: the next message starts a new one
          setSessionInput(null);
        }
      }
      abort.current = null;
      setBusy(false);
    },
    [busy, handleEvent, push, selectedInput, toast],
  );

  const newChat = useCallback(async () => {
    abort.current?.abort();
    const id = sessionId.current;
    sessionId.current = null;
    setItems([]);
    setSessionInput(null);
    setBusy(false);
    if (id) {
      const res = await api.closeAssistantSession(id);
      if (res.error && res.error.status !== 404) toast.error(res.error.message);
    }
  }, [toast]);

  useEffect(
    () => () => {
      abort.current?.abort();
      const id = sessionId.current;
      if (id) void api.closeAssistantSession(id);
    },
    [],
  );

  return { items, busy, sessionInput, send, newChat };
}
