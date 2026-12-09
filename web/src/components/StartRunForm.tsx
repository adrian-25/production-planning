/*
 * Kind: component
 * Purpose: start a solver run. An approver's confirmation approves the run and it is queued. A planner's request shows
 *          "Waiting for approval" until an approver decides. A viewer sees why the form is off. The run name is optional.
 * Used by: RunsScreen.
 */
import { useState, type FormEvent } from 'react';
import { api } from '../api/endpoints';
import type { Approval, RunMode } from '../api/types';
import { useAppData } from '../hooks/useAppData';
import { useAuth } from '../hooks/useAuth';
import { useQuery } from '../hooks/useQuery';
import { baseName } from '../lib/format';
import { modeLabel, roleLabel, statusLabel } from '../lib/labels';
import { XBadge, XButton, XCard, XInput, XSelect, useToast } from '../ui';
import { ConfirmDialog } from './ConfirmDialog';
import { QueryBoundary } from './QueryBoundary';

const NAME_PATTERN = /^[A-Za-z0-9_.-]{1,80}$/;
const MODES: RunMode[] = ['both', 'constrained', 'unconstrained'];

export function StartRunForm({ onStarted }: { onStarted: () => void }) {
  const { user, can } = useAuth();
  const { refreshApprovals } = useAppData();
  const toast = useToast();
  const inputs = useQuery('inputs-for-run', api.listInputs);
  const [inputPath, setInputPath] = useState('');
  const [name, setName] = useState('');
  const [mode, setMode] = useState<RunMode>('both');
  const [preview, setPreview] = useState(false);
  const [nameError, setNameError] = useState<string | undefined>();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState<Approval | null>(null);

  const isApprover = can('run_solver');
  const canRequest = isApprover || can('propose_changes');
  const submitLabel = isApprover ? 'Start run' : 'Request run';

  const send = async () => {
    setBusy(true);
    const res = await api.startRun({ input_path: inputPath, name: name.trim() || undefined, mode, preview });
    setBusy(false);
    setConfirming(false);
    if (res.error || !res.data) {
      toast.error(res.error?.message ?? 'The run could not be started.');
      return;
    }
    if (res.data.status === 'queued') {
      setWaiting(null);
      toast.success('Run approved and queued. It appears in the job list below.');
      onStarted();
    } else {
      setWaiting(res.data.approval);
      toast.info('Run request sent. It is waiting for approval.');
      void refreshApprovals();
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim() && !NAME_PATTERN.test(name.trim())) {
      setNameError('Use letters, digits and _ . - only (up to 80 characters).');
      return;
    }
    setNameError(undefined);
    if (isApprover) setConfirming(true);
    else void send();
  };

  return (
    <XCard title="Start a run">
      <QueryBoundary query={inputs} loadingLabel="Loading inputs…">
        {(files) => (
          <form onSubmit={onSubmit} className="form-grid">
            <XSelect
              label="Input"
              required
              placeholder="Choose an input"
              value={inputPath}
              onChange={(e) => setInputPath(e.target.value)}
              options={files.map((f) => ({ value: f.path, label: f.name }))}
            />
            <XInput label="Run name (optional)" value={name} maxLength={80} error={nameError} hint="Leave empty to get a name made from the input and the time." onChange={(e) => setName(e.target.value)} />
            <XSelect label="Mode" value={mode} onChange={(e) => setMode(e.target.value as RunMode)} options={MODES.map((m) => ({ value: m, label: modeLabel(m) }))} />
            <XInput type="checkbox" label="Preview run (summary only, no workbook, no cause buckets)" checked={preview} onChange={(e) => setPreview(e.target.checked)} />
            <p className="form-grid__wide">
              {isApprover ? 'As an approver, your confirmation approves this run and it is queued.' : 'A request from a planner waits for an approver before it starts.'}
            </p>
            <XButton
              type="submit"
              loading={busy && !confirming}
              disabled={!inputPath}
              disabledReason={canRequest ? undefined : `Your role (${roleLabel(user?.role)}) cannot start or request runs.`}
              data-testid="start-run-submit"
            >
              {submitLabel}
            </XButton>
          </form>
        )}
      </QueryBoundary>

      {waiting ? (
        <div className="notice" role="status" data-testid="run-waiting">
          <p>
            <XBadge tone="warning">{statusLabel('awaiting_approval')}</XBadge> An approver must approve this run before it starts. You can follow it under History &gt; Approvals.
          </p>
          <pre className="approval-card__description">{waiting.description}</pre>
        </div>
      ) : null}

      <ConfirmDialog open={confirming} title="You are approving this run" confirmLabel="Approve and start" busy={busy} onCancel={() => setConfirming(false)} onConfirm={() => void send()}>
        <p>Your confirmation approves this run and it will be queued for the solver.</p>
        <ul>
          <li>Input: {baseName(inputPath)}</li>
          <li>Name: {name.trim() || '(made automatically)'}</li>
          <li>Mode: {modeLabel(mode)}</li>
          <li>{preview ? 'Preview run (summary only, no workbook, no cause buckets)' : 'Full run (workbook written)'}</li>
        </ul>
      </ConfirmDialog>
    </XCard>
  );
}
