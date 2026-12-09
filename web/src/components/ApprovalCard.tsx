/*
 * Kind: component
 * Purpose: one approval request with its full description (preformatted, includes the diff), who asked, and Approve / Decline.
 *          An approver can decide a request someone else made. The person who made the request sees "Needs a different approver".
 *          Everyone without the approver permission just sees that the request is waiting. The API stays the real guard: a 403 or
 *          409 answer is shown as a message here.
 * Used by: AssistantSidebar (cards inside the chat) and ApprovalsScreen.
 */
import { useState } from 'react';
import { api } from '../api/endpoints';
import { useAppData } from '../hooks/useAppData';
import { useAuth } from '../hooks/useAuth';
import { formatDateTime } from '../lib/format';
import { APPROVAL_PERMISSION, approvalKindLabel, sourceLabel } from '../lib/labels';
import { XBadge, XButton, XCard, XInput, XTextArea, useToast } from '../ui';
import { ConfirmDialog } from './ConfirmDialog';

export interface ApprovalCardProps {
  id: string;
  kind: string;
  description: string;
  requestedBy: string;
  /** pending (default), approved, declined or expired. */
  status?: string;
  decidedBy?: string | null;
  reason?: string | null;
  createdAt?: string;
  source?: string;
  /** The change touches cells outside the planner's yellow cells: approving needs a ticked acknowledgement. */
  needsAck?: boolean;
  onDecided?: (approved: boolean) => void;
}

export const OWN_REQUEST_TEXT = 'Needs a different approver';

export function ApprovalCard({ id, kind, description, requestedBy, status = 'pending', decidedBy, reason, createdAt, source, needsAck = false, onDecided }: ApprovalCardProps) {
  const { user, can } = useAuth();
  const { policy, refreshApprovals } = useAppData();
  const toast = useToast();
  const [dialog, setDialog] = useState<'approve' | 'decline' | null>(null);
  const [declineReason, setDeclineReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [decision, setDecision] = useState<{ approved: boolean; by: string } | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);

  const permission = APPROVAL_PERMISSION[kind];
  const hasRole = permission !== undefined && can(permission);
  const isOwn = user !== null && user.username.toLowerCase() === requestedBy.toLowerCase();
  const selfBlocked = isOwn && !policy?.allow_self_approval;
  const state = decision ? (decision.approved ? 'approved' : 'declined') : status;
  const decider = decision ? decision.by : decidedBy;

  const decide = async (approve: boolean) => {
    setBusy(true);
    setProblem(null);
    const res = await api.decideApproval(id, approve, approve ? undefined : declineReason.trim(), approve && needsAck && acknowledged);
    setBusy(false);
    setDialog(null);
    if (res.error) {
      setProblem(res.error.message);
      toast.error(res.error.message);
      return;
    }
    setDecision({ approved: approve, by: user?.username ?? '' });
    toast.success(approve ? 'Request approved.' : 'Request declined.');
    onDecided?.(approve);
    void refreshApprovals();
  };

  const badge =
    state === 'pending' ? (
      <XBadge tone="warning">Waiting for an approver</XBadge>
    ) : state === 'approved' ? (
      <XBadge tone="success">{`Approved${decider ? ` by ${decider}` : ''}`}</XBadge>
    ) : state === 'declined' ? (
      <XBadge tone="danger">{`Declined${decider ? ` by ${decider}` : ''}`}</XBadge>
    ) : (
      <XBadge tone="danger">Expired</XBadge>
    );

  return (
    <XCard title={approvalKindLabel(kind)} level={3} actions={badge} data-testid="approval-card" className="approval-card">
      <p className="approval-card__meta">
        Requested by <strong>{requestedBy}</strong>
        {source ? ` (${sourceLabel(source)})` : ''}
        {createdAt ? ` on ${formatDateTime(createdAt)}` : ''}
      </p>
      <pre className="approval-card__description" aria-label="Full description of the request">
        {description}
      </pre>
      {reason ? <p>Reason given: {reason}</p> : null}
      {problem ? (
        <p className="inline-error" role="alert">
          {problem}
        </p>
      ) : null}
      {state === 'pending' ? (
        hasRole ? (
          <div className="button-row">
            <XButton
              onClick={() => setDialog('approve')}
              disabledReason={selfBlocked ? OWN_REQUEST_TEXT : undefined}
              data-testid="approval-approve"
            >
              Approve
            </XButton>
            <XButton variant="secondary" onClick={() => setDialog('decline')} data-testid="approval-decline">
              Decline
            </XButton>
          </div>
        ) : (
          <p className="approval-card__note" data-testid="approval-no-role">
            {isOwn ? `${OWN_REQUEST_TEXT}. ` : ''}Only an approver can decide this request.
          </p>
        )
      ) : null}

      <ConfirmDialog
        open={dialog === 'approve'}
        title="Approve this request"
        confirmLabel="Yes, approve"
        busy={busy}
        confirmDisabled={needsAck && !acknowledged}
        onCancel={() => setDialog(null)}
        onConfirm={() => void decide(true)}
      >
        <p>You are approving this request: {approvalKindLabel(kind)}. Check the description first. This cannot be undone.</p>
        {needsAck ? (
          <XInput
            type="checkbox"
            label="I know some of these cells are outside the planner's yellow cells, and I accept that."
            checked={acknowledged}
            onChange={(e) => setAcknowledged(e.target.checked)}
            data-testid="approval-ack"
          />
        ) : null}
      </ConfirmDialog>
      <ConfirmDialog
        open={dialog === 'decline'}
        title="Decline this request"
        confirmLabel="Yes, decline"
        busy={busy}
        onCancel={() => setDialog(null)}
        onConfirm={() => void decide(false)}
      >
        <p>The request will be declined and nothing will change.</p>
        <XTextArea label="Reason (optional)" value={declineReason} maxLength={500} onChange={(e) => setDeclineReason(e.target.value)} />
      </ConfirmDialog>
    </XCard>
  );
}
