/*
 * Kind: screen
 * Purpose: Approvals. Pending requests from the assistant or from planners (refreshed every 3 seconds by the app), each with the
 *          full description, who asked, and Approve / Decline. A request you made yourself shows "Needs a different approver".
 * Used by: App (route /approvals).
 */
import { ApprovalCard } from '../components/ApprovalCard';
import { useAppData } from '../hooks/useAppData';
import { XPageTitle, XSpinner } from '../ui';

export function ApprovalsScreen() {
  const { approvals, approvalsLoading } = useAppData();

  return (
    <>
      <XPageTitle title="Approvals" subtitle="Requests waiting for an approver. The list refreshes every 3 seconds." />
      {approvalsLoading ? <XSpinner label="Loading requests…" /> : null}
      {!approvalsLoading && approvals.length === 0 ? <p data-testid="no-approvals">Nothing is waiting for approval.</p> : null}
      {approvals.map((a) => (
        <ApprovalCard
          key={a.id}
          id={a.id}
          needsAck={a.needs_ack === true}
          kind={a.kind}
          description={a.description}
          requestedBy={a.requested_by}
          status={a.status}
          source={a.source}
          createdAt={a.created}
        />
      ))}
    </>
  );
}
