/*
 * Kind: component
 * Purpose: the detail of one change set: who proposed it and why, the assumptions, the exact diff, once applied the what-if result
 *          (before and after of the runs on the original and the new input), and for an approver Apply and Reject with a confirm
 *          dialog. Planners and viewers see a reason instead of the buttons; a 403 or 409 from the API is shown as a message.
 * Used by: ChangesScreen.
 */
import { useState } from 'react';
import { api } from '../api/endpoints';
import type { ChangeDetail } from '../api/types';
import { useAppData } from '../hooks/useAppData';
import { useAuth } from '../hooks/useAuth';
import { useQuery } from '../hooks/useQuery';
import { baseName, formatDateTime } from '../lib/format';
import { roleLabel, statusLabel, statusTone } from '../lib/labels';
import { XBadge, XButton, XInput, XTextArea, useToast } from '../ui';
import { ConfirmDialog } from './ConfirmDialog';
import { DiffTable } from './DiffTable';
import { QueryBoundary } from './QueryBoundary';
import { WhatIfResult } from './WhatIfResult';

export function ChangeDetailPanel({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { user, can } = useAuth();
  const { policy } = useAppData();
  const toast = useToast();
  const detail = useQuery(`change:${id}`, () => api.getChange(id));
  const [dialog, setDialog] = useState<'apply' | 'reject' | null>(null);
  const [why, setWhy] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);

  const act = async (kind: 'apply' | 'reject') => {
    setBusy(true);
    setProblem(null);
    const res = kind === 'apply' ? await api.applyChange(id, acknowledged) : await api.rejectChange(id, why.trim());
    setBusy(false);
    setDialog(null);
    if (res.error) {
      setProblem(res.error.message);
      toast.error(res.error.message);
    } else {
      toast.success(kind === 'apply' ? 'Change applied. A new input version was created.' : 'Change rejected.');
      setWhy('');
      void detail.reload();
      onChanged();
    }
  };

  const reasonToBlock = (c: ChangeDetail): string | undefined => {
    if (!can('apply_changes')) return `Only an approver can apply or reject changes (your role: ${roleLabel(user?.role)}).`;
    return c.requested_by.toLowerCase() === user?.username.toLowerCase() && !policy?.allow_self_approval ? 'You proposed this change: it needs a different approver.' : undefined;
  };

  return (
    <QueryBoundary query={detail} loadingLabel="Loading the change set…">
      {(c) => {
        const pending = c.status === 'pending';
        const approverOnlyReason = !can('apply_changes') ? reasonToBlock(c) : undefined;
        return (
          <>
            <p className="badge-row">
              <XBadge tone={statusTone(c.status)}>{statusLabel(c.status)}</XBadge>
              <span>
                Proposed by {c.requested_by} on {formatDateTime(c.created)}
                {c.approved_by ? `; decided by ${c.approved_by}` : ''}
                {c.applied ? `; applied ${formatDateTime(c.applied)}` : ''}
              </span>
            </p>
            <p>
              <strong>Why:</strong> {c.reason}
            </p>
            <p>
              Input: {baseName(c.input_path)}
              {c.output_path ? `; new version: ${baseName(c.output_path)}` : ''}
            </p>
            {c.assumptions && c.assumptions.length > 0 ? (
              <>
                <p>
                  <strong>Assumptions:</strong>
                </p>
                <ul data-testid="change-assumptions">
                  {c.assumptions.map((a, i) => (
                    <li key={i}>{a}</li>
                  ))}
                </ul>
              </>
            ) : null}
            {c.errors.length > 0 ? (
              <ul className="inline-error" role="alert">
                {c.errors.map((e, i) => (
                  <li key={i}>{typeof e === 'string' ? e : (e.message ?? 'Unknown problem')}</li>
                ))}
              </ul>
            ) : null}
            <DiffTable diff={c.diff} />
            {c.status === 'applied' ? <WhatIfResult id={c.id} /> : null}
            {problem ? (
              <p className="inline-error" role="alert" data-testid="change-problem">
                {problem}
              </p>
            ) : null}
            {pending ? (
              <div className="button-row">
                <XButton onClick={() => setDialog('apply')} disabledReason={reasonToBlock(c)} data-testid="change-apply">
                  Apply
                </XButton>
                <XButton variant="secondary" onClick={() => setDialog('reject')} disabledReason={approverOnlyReason} data-testid="change-reject">
                  Reject
                </XButton>
              </div>
            ) : null}
            {pending && (c.non_yellow ?? 0) > 0 ? (
              <p className="inline-error" role="status" data-testid="change-non-yellow">
                {c.non_yellow} of {c.diff.length} cell(s) are outside the planner's yellow cells (see the "Planner cell" column).
              </p>
            ) : null}
            <ConfirmDialog
              open={dialog === 'apply'}
              title="Apply this change"
              confirmLabel="Yes, apply"
              busy={busy}
              confirmDisabled={(c.non_yellow ?? 0) > 0 && !acknowledged}
              onCancel={() => setDialog(null)}
              onConfirm={() => void act('apply')}
            >
              <p>
                You are approving and applying {c.diff.length} cell change{c.diff.length === 1 ? '' : 's'} to {baseName(c.input_path)}. A new input version is created; the original file is not touched.
              </p>
              {(c.non_yellow ?? 0) > 0 ? (
                <XInput
                  type="checkbox"
                  label="I know some of these cells are outside the planner's yellow cells, and I accept that."
                  checked={acknowledged}
                  onChange={(e) => setAcknowledged(e.target.checked)}
                  data-testid="change-ack"
                />
              ) : null}
            </ConfirmDialog>
            <ConfirmDialog
              open={dialog === 'reject'}
              title="Reject this change"
              confirmLabel="Yes, reject"
              busy={busy}
              confirmDisabled={why.trim().length < 3}
              onCancel={() => setDialog(null)}
              onConfirm={() => void act('reject')}
            >
              <p>The change set will be marked as rejected and nothing is applied.</p>
              <XTextArea label="Why are you rejecting it? (required, at least 3 characters)" value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} />
            </ConfirmDialog>
          </>
        );
      }}
    </QueryBoundary>
  );
}
