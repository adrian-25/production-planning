/*
 * Kind: screen
 * Purpose: Audit. The latest 200 events (who did what and when), a filter by event, and a "Verify chain" button that asks the API
 *          whether the audit log has been tampered with.
 * Used by: App (route /audit).
 */
import { useMemo, useState } from 'react';
import { api } from '../api/endpoints';
import type { AuditEvent, AuditVerify } from '../api/types';
import { QueryBoundary } from '../components/QueryBoundary';
import { useAuth } from '../hooks/useAuth';
import { useQuery } from '../hooks/useQuery';
import { formatDateTime, truncate } from '../lib/format';
import { auditEventLabel, roleLabel } from '../lib/labels';
import { XBadge, XButton, XCard, XPageTitle, XSelect, XTable, type XColumn, useToast } from '../ui';

const HIDDEN_FIELDS = new Set(['ts', 'event', 'actor', 'prev', 'hash']);

function details(e: AuditEvent): string {
  const parts = Object.entries(e)
    .filter(([k]) => !HIDDEN_FIELDS.has(k))
    .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`);
  return truncate(parts.join('; '), 300);
}

const columns: XColumn<AuditEvent>[] = [
  { key: 'ts', header: 'When', render: (e) => formatDateTime(e.ts) },
  { key: 'event', header: 'Event', render: (e) => auditEventLabel(e.event) },
  { key: 'actor', header: 'Who', render: (e) => e.actor ?? '' },
  { key: 'details', header: 'Details', render: (e) => <code className="wrap">{details(e)}</code> },
];

export function AuditScreen() {
  const { user, can } = useAuth();
  const toast = useToast();
  const allowed = can('read_audit');
  const audit = useQuery(allowed ? 'audit' : null, () => api.listAudit(200));
  const [event, setEvent] = useState('');
  const [verifying, setVerifying] = useState(false);
  const [verdict, setVerdict] = useState<AuditVerify | null>(null);

  const eventNames = useMemo(() => [...new Set((audit.data ?? []).map((e) => e.event))].sort(), [audit.data]);

  const verify = async () => {
    setVerifying(true);
    const res = await api.verifyAudit();
    setVerifying(false);
    if (res.error || !res.data) toast.error(res.error?.message ?? 'The check could not be done.');
    else setVerdict(res.data);
  };

  if (!allowed) {
    return (
      <>
        <XPageTitle title="Audit" />
        <p data-testid="audit-not-allowed">Your role ({roleLabel(user?.role)}) may not read the audit log.</p>
      </>
    );
  }

  return (
    <>
      <XPageTitle title="Audit" subtitle="Who proposed, approved, ran and refused what." />
      <XCard
        title="Audit chain"
        actions={
          <XButton variant="secondary" loading={verifying} onClick={() => void verify()} data-testid="audit-verify">
            Verify chain
          </XButton>
        }
      >
        {verdict ? (
          <p role="status" data-testid="audit-verdict">
            <XBadge tone={verdict.ok ? 'success' : 'danger'}>{verdict.ok ? 'Chain intact' : 'Chain broken'}</XBadge> {verdict.message}
          </p>
        ) : (
          <p>Each event is linked to the one before it. Verify to check that none was changed or removed.</p>
        )}
      </XCard>
      <XCard title="Events">
        <QueryBoundary query={audit} loadingLabel="Loading events…">
          {(rows) => {
            const shown = event ? rows.filter((r) => r.event === event) : rows;
            return (
              <>
                <XSelect label="Filter by event" value={event} placeholder="All events" onChange={(e) => setEvent(e.target.value)} options={eventNames.map((n) => ({ value: n, label: auditEventLabel(n) }))} />
                <p>
                  Showing {shown.length} of the latest {rows.length} events.
                </p>
                <XTable caption="Audit events" hideCaption columns={columns} rows={shown} rowKey={(e, i) => `${e.hash ?? e.ts}-${i}`} emptyText="No events." />
              </>
            );
          }}
        </QueryBoundary>
      </XCard>
    </>
  );
}
