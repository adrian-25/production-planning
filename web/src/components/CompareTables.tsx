/*
 * Kind: component
 * Purpose: shows a compare response: the headline sentence, the note, the before / after / change tables the API returns
 *          (headline measures, lost by cause, additional manpower, by month, SKUs at zero days, changed checks, SKUs with the
 *          biggest change in lost units) and the material bottlenecks (under the material banner). Nothing is calculated here.
 * Used by: CompareScreen.
 */
import type { BeforeAfter, CompareResult } from '../api/types';
import { formatDelta, formatNumber, formatPercent } from '../lib/format';
import { bucketOfCause, causeLabel, checkLabel, humanize, type LossBucket } from '../lib/labels';
import { XCard, XTable, type XColumn } from '../ui';
import { LossBucketTag, LossLegend } from './LossBucketTag';
import { MaterialBanner } from './MaterialBanner';

type DeltaRecord = BeforeAfter & { delta?: number | null; delta_points?: number | null };
interface Row {
  label: string;
  rec: DeltaRecord | undefined;
  bucket?: LossBucket | null;
}

function deltaOf(rec: DeltaRecord | undefined): number | null | undefined {
  return rec?.delta ?? rec?.delta_points;
}

export function CompareTables({ result }: { result: CompareResult }) {
  const [beforeLabel = 'before', afterLabel = 'after'] = result.labels ?? [];

  const columns = (first: string, unit: string, percent = false): XColumn<Row>[] => {
    const fmt = (v: unknown) => (percent ? formatPercent(v) : formatNumber(v));
    return [
      { key: 'label', header: first, render: (r) => (r.bucket ? <LossBucketTag bucket={r.bucket}>{r.label}</LossBucketTag> : r.label) },
      { key: 'before', header: `${beforeLabel} (${unit})`, align: 'right', render: (r) => fmt(r.rec?.[beforeLabel]) },
      { key: 'after', header: `${afterLabel} (${unit})`, align: 'right', render: (r) => fmt(r.rec?.[afterLabel]) },
      { key: 'delta', header: 'Change', align: 'right', render: (r) => formatDelta(deltaOf(r.rec), percent ? 2 : 0) },
    ];
  };

  const table = (caption: string, first: string, unit: string, rows: Row[], percent = false) => (
    <XCard title={caption} level={3}>
      <XTable caption={caption} hideCaption columns={columns(first, unit, percent)} rows={rows} rowKey={(r) => r.label} dense />
    </XCard>
  );

  const headline: Row[] = [
    { label: 'Fill rate', rec: result.fill_pct },
    { label: 'Demand', rec: result.demand_total },
    { label: 'Production', rec: result.production_total },
    { label: 'Shortfall', rec: result.shortfall_total },
    { label: 'Overtime (person-hours)', rec: result.overtime_person_hours },
  ].filter((r) => r.rec !== undefined);

  const fillRow = headline.filter((r) => r.label === 'Fill rate');
  const unitRows = headline.filter((r) => r.label !== 'Fill rate');
  const months = Object.entries(result.by_month ?? {});
  const bottlenecks = result.material_bottlenecks;
  const topChanges = result.sku_lost_units_top_changes ?? [];
  const topKeys = topChanges[0] ? Object.keys(topChanges[0]) : [];

  return (
    <div data-testid="compare-result">
      {result.headline ? (
        <p className="headline" data-testid="compare-headline">
          {result.headline}
        </p>
      ) : null}
      {result.note ? (
        <p className="notice" role="note">
          {result.note}
        </p>
      ) : null}

      {fillRow.length ? table('Fill rate', 'Measure', '%', fillRow, true) : null}
      {unitRows.length ? table('Totals', 'Measure', 'units', unitRows) : null}
      {result.lost_by_cause ? <LossLegend /> : null}
      {result.lost_by_cause ? table('Lost units by cause', 'Cause', 'units', Object.entries(result.lost_by_cause).map(([k, rec]) => ({ label: causeLabel(k), rec, bucket: bucketOfCause(k) }))) : null}
      {result.additional_mp_peak ? table('Additional manpower at the peak month', 'Plant', 'people', Object.entries(result.additional_mp_peak).map(([k, rec]) => ({ label: k, rec }))) : null}
      {months.length ? table('Lost units by month', 'Month', 'units', months.map(([m, v]) => ({ label: m, rec: v.lost }))) : null}
      {months.length ? table('Production by month', 'Month', 'units', months.map(([m, v]) => ({ label: m, rec: v.production }))) : null}

      {result.skus_at_zero_days ? (
        <XCard title="SKUs at zero days of cover" level={3}>
          <XTable
            caption="SKUs at zero days of cover"
            hideCaption
            dense
            columns={[
              { key: 'month', header: 'Month' },
              { key: 'before', header: `${beforeLabel} (SKUs)`, align: 'right', render: (r: { month: string; rec: BeforeAfter }) => formatNumber(r.rec[beforeLabel]) },
              { key: 'after', header: `${afterLabel} (SKUs)`, align: 'right', render: (r: { month: string; rec: BeforeAfter }) => formatNumber(r.rec[afterLabel]) },
            ]}
            rows={Object.entries(result.skus_at_zero_days).map(([month, rec]) => ({ month, rec }))}
            rowKey={(r) => r.month}
          />
        </XCard>
      ) : null}

      {result.checks_changed && Object.keys(result.checks_changed).length > 0 ? (
        <XCard title="Solver checks that changed" level={3}>
          <XTable
            caption="Solver checks that changed"
            hideCaption
            dense
            columns={[
              { key: 'id', header: 'Check' },
              { key: 'before', header: beforeLabel, render: (r: { id: string; pair: [string | null, string | null] }) => checkLabel(r.pair[0]) },
              { key: 'after', header: afterLabel, render: (r: { id: string; pair: [string | null, string | null] }) => checkLabel(r.pair[1]) },
            ]}
            rows={Object.entries(result.checks_changed).map(([id, pair]) => ({ id, pair }))}
            rowKey={(r) => r.id}
          />
        </XCard>
      ) : null}

      {topChanges.length > 0 ? (
        <XCard title="SKUs with the biggest change in lost units" level={3}>
          <XTable
            caption="SKUs with the biggest change in lost units"
            hideCaption
            dense
            columns={topKeys.map((k) => ({
              key: k,
              header: k === 'delta' ? 'Change (units)' : k === 'sku' ? 'SKU' : humanize(k),
              align: typeof topChanges[0]?.[k] === 'number' && k !== 'sku' ? ('right' as const) : undefined,
              render: (r: Record<string, unknown>) => (k === 'delta' ? formatDelta(r[k]) : typeof r[k] === 'number' && k !== 'sku' ? formatNumber(r[k]) : String(r[k] ?? '')),
            }))}
            rows={topChanges}
            rowKey={(_r, i) => String(i)}
          />
        </XCard>
      ) : null}

      {bottlenecks ? (
        <XCard title="Material bottlenecks" level={3}>
          <MaterialBanner />
          <XTable
            caption="Material bottlenecks that changed"
            hideCaption
            dense
            columns={[
              { key: 'code', header: 'RM/PM code' },
              { key: 'state', header: 'What changed' },
              { key: 'description', header: 'Description' },
              { key: 'detail', header: 'Units released if fixed alone (solver test)' },
            ]}
            rows={[
              ...Object.entries(bottlenecks.new).map(([code, v]) => ({ code, state: 'New bottleneck', description: String(v.description ?? ''), detail: formatNumber(v.released_if_fixed_alone) })),
              ...Object.entries(bottlenecks.cleared).map(([code, v]) => ({ code, state: 'Cleared', description: String(v.description ?? ''), detail: formatNumber(v.released_if_fixed_alone) })),
              ...Object.entries(bottlenecks.still_limiting).map(([code, v]) => ({
                code,
                state: 'Still limiting',
                description: String(v.description ?? ''),
                detail: `${formatNumber(v[beforeLabel])} to ${formatNumber(v[afterLabel])}`,
              })),
            ]}
            rowKey={(r) => `${r.state}-${r.code}`}
            emptyText="No change in the material bottlenecks."
          />
        </XCard>
      ) : null}
    </div>
  );
}
