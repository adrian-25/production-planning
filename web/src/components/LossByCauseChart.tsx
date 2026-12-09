/*
 * Kind: component
 * Purpose: lost units for the whole horizon by cause, three bars ranked largest first, each in its Dashboard colour, with the same
 *          figures as a table behind the "Show as table" button. Values are the API's lost_by_cause, unchanged.
 * Used by: RunKpis.
 */
import { formatNumber } from '../lib/format';
import { LOSS_BUCKET_NAME, bucketOfCause, causeLabel } from '../lib/labels';
import { KeyValueTable } from './KeyValueTable';
import { LossBars, type LossRow } from './LossBars';
import { LossChartCard } from './LossChartCard';

export function LossByCauseChart({ causes }: { causes: Record<string, number | null> }) {
  const entries = Object.entries(causes)
    .map(([key, value]) => ({ key, value, bucket: bucketOfCause(key) }))
    .filter((e): e is { key: string; value: number | null; bucket: NonNullable<ReturnType<typeof bucketOfCause>> } => e.bucket !== null)
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
  const rows: LossRow[] = entries.map((e) => ({ key: e.key, label: causeLabel(e.key), total: e.value, segments: [{ bucket: e.bucket, value: e.value }] }));
  const top = entries[0];
  const reading = top && (top.value ?? 0) > 0 ? `The largest cause is ${LOSS_BUCKET_NAME[top.bucket]}, ${formatNumber(top.value)} units over the whole horizon.` : 'No lost units in this run.';
  return (
    <LossChartCard
      title="Lost units by cause"
      reading={reading}
      chart={<LossBars rows={rows} ariaLabel="Lost units by cause, whole horizon" />}
      table={
        <KeyValueTable
          caption="Lost units by cause, whole horizon"
          labelHeader="Cause"
          rows={entries.map((e) => ({ label: causeLabel(e.key), value: formatNumber(e.value), unit: 'units', bucket: e.bucket }))}
        />
      }
    />
  );
}
