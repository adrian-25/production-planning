/*
 * Kind: screen
 * Purpose: Changes. Lists change sets and shows the exact diff of the one selected. An approver can apply or reject a pending change
 *          after a confirm dialog (never one they proposed themselves). Planners and viewers see why they cannot. If the API refuses
 *          (403 or 409) the message is shown.
 * Used by: App (route /changes).
 */
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/endpoints';
import type { ChangeBrief } from '../api/types';
import { ChangeDetailPanel } from '../components/ChangeDetailPanel';
import { QueryBoundary } from '../components/QueryBoundary';
import { useQuery } from '../hooks/useQuery';
import { baseName, shortId } from '../lib/format';
import { statusLabel, statusTone } from '../lib/labels';
import { XBadge, XButton, XCard, XPageTitle, XTable, type XColumn } from '../ui';

const columns = (selected: string | null, onOpen: (id: string) => void): XColumn<ChangeBrief>[] => [
  { key: 'id', header: 'Change set', render: (c) => <span title={c.id}>{shortId(c.id)}</span> },
  { key: 'status', header: 'Status', render: (c) => <XBadge tone={statusTone(c.status)}>{statusLabel(c.status)}</XBadge> },
  { key: 'by', header: 'Proposed by', render: (c) => c.requested_by },
  { key: 'reason', header: 'Why' },
  { key: 'input', header: 'Input', render: (c) => baseName(c.input_path) },
  { key: 'n', header: 'Cells changed', align: 'right', render: (c) => String(c.n_changes) },
  {
    key: 'open',
    header: 'Diff',
    render: (c) => (
      <XButton variant={c.id === selected ? 'primary' : 'secondary'} onClick={() => onOpen(c.id)} aria-label={`Show the diff of change set ${shortId(c.id)}`} aria-pressed={c.id === selected}>
        {c.id === selected ? 'Showing' : 'Show'}
      </XButton>
    ),
  },
];

export function ChangesScreen() {
  const [params, setParams] = useSearchParams();
  const selected = params.get('change');
  const changes = useQuery('changes', api.listChanges);

  return (
    <>
      <XPageTitle title="Changes" subtitle="Proposed what-if changes to an input, with the exact diff." />
      <XCard title="Change sets">
        <QueryBoundary query={changes} loadingLabel="Loading change sets…">
          {(rows) => (
            <XTable
              caption="Change sets"
              hideCaption
              columns={columns(selected, (id) => setParams({ change: id }, { replace: true }))}
              rows={rows}
              rowKey={(c) => c.id}
              emptyText="No change sets yet. A planner proposes one, or the assistant does."
            />
          )}
        </QueryBoundary>
      </XCard>
      {selected ? (
        <XCard title={`Change set ${shortId(selected)}`}>
          <ChangeDetailPanel key={selected} id={selected} onChanged={() => void changes.reload()} />
        </XCard>
      ) : (
        <p>Choose a change set above to see its diff.</p>
      )}
    </>
  );
}
