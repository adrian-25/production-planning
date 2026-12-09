/*
 * Kind: component
 * Purpose: renders one item of the assistant conversation: the user's question, the assistant's answer (markdown-lite),
 *          a tool chip, an approval card ("Waiting for an approver") or a notice.
 * Used by: AssistantSidebar.
 */
import { useState } from 'react';
import type { ChatItem } from '../hooks/useAssistant';
import { useAppData } from '../hooks/useAppData';
import { useAuth } from '../hooks/useAuth';
import { api } from '../api/endpoints';
import { XButton } from '../ui';
import { ApprovalCard } from './ApprovalCard';
import { Markdown } from './Markdown';

// When each message first appeared, kept by id so a collapsed and reopened panel shows the original times (the hook keeps no clock).
const FIRST_SEEN = new Map<number, string>();
function firstSeen(id: number): string {
  let t = FIRST_SEEN.get(id);
  if (t === undefined) {
    t = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    FIRST_SEEN.set(id, t);
  }
  return t;
}

export function ChatMessage({ item }: { item: ChatItem }) {
  const [time] = useState(() => firstSeen(item.id));
  const { user } = useAuth();
  const { approvals } = useAppData();

  switch (item.kind) {
    case 'user':
      return (
        <div className="chat-row chat-row--user">
          <div className="chat chat--user">
            <p className="chat__who visually-hidden">You</p>
            <p className="chat__text">{item.text}</p>
          </div>
          {time ? <p className="chat__time">{time}</p> : null}
        </div>
      );
    case 'assistant':
      return (
        <div className="chat-row chat-row--assistant">
          <div className="chat chat--assistant">
            <p className="chat__who visually-hidden">Assistant</p>
            <Markdown text={item.text} />
          </div>
          {time ? <p className="chat__time">{time}</p> : null}
        </div>
      );
    case 'tool':
      // The assistant's working is not shown in the chat (the typing indicator covers the wait); every tool call is in the audit log.
      return null;
    case 'opened':
      return (
        <p className="chat__notice chat__notice--info" data-testid="chat-opened">
          Opened {item.url.split('?')[0]} for you.
        </p>
      );
    case 'artifact':
      return (
        <div className="chat chat--artifact" data-testid="chat-artifact">
          <p className="chat__who">Excel file</p>
          <p className="chat__text">
            {item.title} ({item.rows} row{item.rows === 1 ? '' : 's'})
          </p>
          <XButton href={api.artifactUrl(item.name)} variant="secondary" data-testid="artifact-download">
            Download {item.name}
          </XButton>
        </div>
      );
    case 'approval': {
      // The chat belongs to the signed-in user, so they made the request unless the approvals list says otherwise.
      const known = approvals.find((a) => a.id === item.approvalId);
      const requestedBy = known?.requested_by ?? user?.username ?? '';
      return (
        <ApprovalCard
          id={item.approvalId}
          needsAck={known?.needs_ack === true}
          kind={item.approvalKind}
          description={item.description}
          requestedBy={requestedBy}
          status={item.status}
          decidedBy={item.by || null}
          reason={item.reason || null}
        />
      );
    }
    default:
      return (
        <p className={`chat__notice chat__notice--${item.tone}`} role={item.tone === 'error' ? 'alert' : undefined}>
          {item.text}
        </p>
      );
  }
}
