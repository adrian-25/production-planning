/*
 * Kind: screen
 * Purpose: Step 4 of the guided flow, "What-if". Says how a what-if goes (ask the assistant, a second person approves, run both inputs),
 *          lists the change sets, and for the chosen one shows the exact cells, the approval buttons for an approver and the before and
 *          after of the plan. Approvals and the audit log are under History.
 * Used by: App (route /whatif).
 */
import { useSearchParams, Link } from 'react-router-dom';
import { api } from '../api/endpoints';
import { ChangeDetailPanel } from '../components/ChangeDetailPanel';
import { FlowNext } from '../components/FlowNext';
import { FlowStepper } from '../components/FlowStepper';
import { QueryBoundary } from '../components/QueryBoundary';
import { useAppData } from '../hooks/useAppData';
import { useQuery } from '../hooks/useQuery';
import { shortId } from '../lib/format';
import { statusLabel } from '../lib/labels';
import { XCard, XPageTitle, XSelect } from '../ui';

export function WhatIfScreen() {
  const [params, setParams] = useSearchParams();
  const selected = params.get('change');
  const changes = useQuery('changes', api.listChanges);
  const { approvals } = useAppData();

  return (
    <>
      <XPageTitle title="What-if" subtitle="Step 4 of 4. Test a change with approval, then compare the plan before and after." />
      <FlowStepper current={4} />
      <XCard title="How a what-if works">
        <ol className="flow-howto">
          <li>
            <strong>Ask.</strong> Describe the change to the assistant on the right, in plain words. It states its assumptions and proposes the exact cells. Nothing changes yet.
          </li>
          <li>
            <strong>Approve.</strong> A different person with the approver role applies the change below. The original input is never edited; a new version is saved.
          </li>
          <li>
            <strong>Compare.</strong> Run the original and the new version in step 2. The before and after appear here.
          </li>
        </ol>
        {approvals.length > 0 ? (
          <p className="notice" role="note">
            {approvals.length} request{approvals.length === 1 ? ' is' : 's are'} waiting for an approver. See <Link to="/approvals">History &gt; Approvals</Link>.
          </p>
        ) : null}
      </XCard>
      <XCard title="Change sets">
        <QueryBoundary query={changes} loadingLabel="Loading change sets…">
          {(rows) =>
            rows.length === 0 ? (
              <p>No change sets yet. Ask the assistant to propose one.</p>
            ) : (
              <XSelect
                label="Change set"
                placeholder="Choose a change set"
                value={selected ?? ''}
                onChange={(e) => setParams(e.target.value ? { change: e.target.value } : {}, { replace: true })}
                options={rows.map((c) => ({ value: c.id, label: `${shortId(c.id)} · ${statusLabel(c.status)} · ${c.reason}` }))}
              />
            )
          }
        </QueryBoundary>
      </XCard>
      {selected ? (
        <XCard title={`Change set ${shortId(selected)}`}>
          <ChangeDetailPanel key={selected} id={selected} onChanged={() => void changes.reload()} />
        </XCard>
      ) : null}
      <FlowNext current={4} />
    </>
  );
}
