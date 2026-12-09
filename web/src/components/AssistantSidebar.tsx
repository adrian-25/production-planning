/*
 * Kind: component
 * Purpose: the collapsible assistant panel on every screen after sign-in. Shows which input the assistant is using (and lets the user
 *          pick another), starter prompts, the conversation, a typing indicator and a New chat button. Open or closed is remembered
 *          in sessionStorage only. The input is disabled while the assistant is answering.
 * Used by: AppShell.
 */
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { api } from '../api/endpoints';
import { useAssistant } from '../hooks/useAssistant';
import { useQuery } from '../hooks/useQuery';
import { useSessionFlag } from '../hooks/useSessionFlag';
import { baseName } from '../lib/format';
import { isSyntheticName } from '../lib/labels';
import { pageContext, safeAppUrl } from '../lib/pageContext';
import { XButton, XIconButton, XSelect, XTextArea } from '../ui';
import { AssistantOrb, ORB_STATE_TEXT, orbStateOf, usePageHidden } from './AssistantOrb';
import { BotLauncher } from './BotLauncher';
import { ChatMessage } from './ChatMessage';
import { SyntheticBadge } from './SyntheticBadge';
import { TypingIndicator } from './TypingIndicator';

export const ASSISTANT_OPEN_KEY = 'moz.assistant.open';
export const ASSISTANT_WIDE_KEY = 'moz.assistant.wide';
export const STARTER_PROMPTS = ['Check the current input', 'How did the plan come out?', 'What limits the plan most?'];

export function AssistantSidebar() {
  const [open, setOpen] = useSessionFlag(ASSISTANT_OPEN_KEY, false);
  const [wide, setWide] = useSessionFlag(ASSISTANT_WIDE_KEY, false);
  const [selected, setSelected] = useState('');
  const [draft, setDraft] = useState('');
  const inputs = useQuery('inputs-for-assistant', api.listInputs, { silent: true });
  const location = useLocation();
  const navigate = useNavigate();
  // The assistant may ask the app to open a page. Only app-internal addresses of known screens are followed.
  const goTo = useCallback(
    (url: string): boolean => {
      const safe = safeAppUrl(url);
      if (safe) navigate(safe);
      return safe !== null;
    },
    [navigate],
  );
  const chat = useAssistant(selected || null, goTo);
  const here = () => pageContext(location.pathname, location.search);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'end' });
  }, [chat.items.length, chat.busy]);

  const orb = orbStateOf(chat.items, chat.busy);
  const hidden = usePageHidden();

  if (!open) {
    return <BotLauncher onOpen={() => setOpen(true)} state={orb} />;
  }

  const options = (inputs.data ?? []).map((i) => ({ value: i.path, label: i.name }));
  const usingPath = chat.sessionInput ?? selected;
  const usingName = usingPath ? baseName(usingPath) : null;

  const submit = () => {
    const text = draft;
    if (!text.trim() || chat.busy) return;
    setDraft('');
    void chat.send(text, here());
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  const changeInput = (path: string) => {
    if (chat.items.length > 0 || chat.sessionInput) void chat.newChat();
    setSelected(path);
  };

  return (
    <aside
      className={`assistant assistant--open${wide ? ' assistant--wide' : ''}${chat.items.length === 0 ? ' assistant--empty' : ''}${hidden ? ' assistant--paused' : ''}`}
      aria-label="Planning assistant"
      data-testid="assistant-panel"
    >
      <div className="assistant__aurora" aria-hidden="true" />
      <div className="assistant__header">
        <XIconButton className="assistant__icon" aria-label="Collapse" title="Collapse the assistant" aria-expanded onClick={() => setOpen(false)} data-testid="assistant-close">
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
            <path d="M15 5l-7 7 7 7M9 12h11" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </XIconButton>
        <div className="assistant__brand">
          <AssistantOrb state={orb} size={40} />
          <div>
            <h2 className="assistant__title">Assistant</h2>
            <p className="assistant__tagline" role="status" data-testid="assistant-state">
              {ORB_STATE_TEXT[orb]}
            </p>
          </div>
        </div>
        <XIconButton
          className="assistant__icon"
          aria-label={wide ? 'Shrink the assistant' : 'Extend the assistant'}
          title={wide ? 'Make the assistant narrower' : 'Make the assistant wider'}
          aria-pressed={wide}
          onClick={() => setWide(!wide)}
          data-testid="assistant-extend"
        >
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
            <path
              d={wide ? 'M10 4v6H4M14 20v-6h6M10 10L4 4M14 14l6 6' : 'M4 10V4h6M20 14v6h-6M4 4l6 6M20 20l-6-6'}
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </XIconButton>
        <XIconButton className="assistant__icon" aria-label="New chat" title="Start a new chat" onClick={() => void chat.newChat()} data-testid="assistant-new-chat">
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
            <path d="M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </XIconButton>
      </div>

      <div className="assistant__input">
        <XSelect
          label="Input the assistant is using"
          options={options}
          value={selected}
          placeholder="Server default input"
          disabled={chat.busy}
          onChange={(e) => changeInput(e.target.value)}
        />
        <p className="assistant__using" data-testid="assistant-using">
          Using: {usingName ?? 'the server default input'} {usingName && isSyntheticName(usingName) ? <SyntheticBadge /> : null}
        </p>
      </div>

      <div className="assistant__log" role="log" aria-live="polite" aria-busy={chat.busy} aria-label="Conversation">
        {chat.items.length === 0 ? (
          <div className="assistant__starters">
            <div className="assistant__hero">
              <AssistantOrb state={orb} size={132} />
              <p className="assistant__hello">Hi, I am your planning assistant.</p>
              <p className="assistant__hint">Ask about the current input, a run, or a what-if.</p>
            </div>
            <p className="assistant__try">Try one of these:</p>
            <ul className="assistant__starter-list">
              {STARTER_PROMPTS.map((p) => (
                <li key={p}>
                  <XButton variant="secondary" disabled={chat.busy} onClick={() => void chat.send(p, here())}>
                    {p}
                  </XButton>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          chat.items.map((item) => <ChatMessage key={item.id} item={item} />)
        )}
        {chat.busy ? <TypingIndicator /> : null}
        <div ref={endRef} />
      </div>

      <form
        className="assistant__composer"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <div className="assistant__pill">
          <XTextArea
            label="Ask the assistant"
            hideLabel
            placeholder={chat.busy ? 'The assistant is answering…' : 'Write anything here...'}
            value={draft}
            maxLength={4000}
            rows={1}
            disabled={chat.busy}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            data-testid="assistant-input"
          />
          <XIconButton type="submit" className="assistant__send" aria-label="Send" title="Send" disabled={chat.busy || draft.trim() === ''} data-testid="assistant-send">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
              <path d="M12 19V5M5 12l7-7 7 7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </XIconButton>
        </div>
        <p className="assistant__keys">Enter to send, Shift+Enter for a new line</p>
      </form>
    </aside>
  );
}
