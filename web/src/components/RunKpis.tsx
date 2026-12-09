/*
 * Kind: component
 * Purpose: the figures of one run exactly as the API summary gives them: plan mode, horizon, demand, production, shortfall, fill rate,
 *          lost units by cause and by month, overtime, additional manpower, SKUs at zero days, checks and the material block.
 *          Nothing is calculated here; every number is formatted text of an API value, with its unit.
 * Used by: RunDetailScreen.
 */
import type { MonthFigures, RunSummaryResponse } from '../api/types';
import { formatNumber, formatPercent } from '../lib/format';
import { PREVIEW_LABEL, checkLabel, checkTone, humanize, modeLabel } from '../lib/labels';
import { XBadge, XCard, XTable } from '../ui';
import { KeyValueTable } from './KeyValueTable';
import { KpiStrip } from './KpiStrip';
import { FillByMonthChart } from './FillByMonthChart';
import { MaterialBanner } from './MaterialBanner';

const MATERIAL_LABELS: Record<string, string> = {
  components: 'Components checked',
  negative_anywhere: 'Components with a negative balance in any month',
  negative_inside_lead_time: 'Components with a negative balance inside their lead time',
  enforced_components: 'Components enforced as a limit',
};

const monthFields: { key: keyof MonthFigures; header: string }[] = [
  { key: 'demand', header: 'Demand (units)' },
  { key: 'production', header: 'Production (units)' },
  { key: 'lost', header: 'Lost (units)' },
  { key: 'lost_rm_pm', header: 'Lost: RM/PM shortage (units)' },
  { key: 'lost_capacity', header: 'Lost: no capacity (units)' },
  { key: 'lost_data_other', header: 'Lost: data gap or not planned (units)' },
];

export function RunKpis({ response }: { response: RunSummaryResponse }) {
  const s = response.summary;
  const isPreview = response.kind === 'preview';
  const hasCauses = s.lost_by_cause !== null;
  const fields = monthFields.filter((f) => hasCauses || !f.key.startsWith('lost_'));
  const months = s.horizon.map((m) => ({ month: m, ...(s.by_month[m] ?? {}) }));

  return (
    <>
      {isPreview ? (
        <p className="notice" role="note" data-testid="preview-notice">
          <XBadge tone="warning">{PREVIEW_LABEL}</XBadge> {response.note ?? ''}
        </p>
      ) : null}

      <KpiStrip summary={s} />

      <XCard title="Headline figures" level={3}>
        <KeyValueTable
          caption="Headline figures"
          rows={[
            { label: 'Plan mode', value: modeLabel(s.plan_mode) },
            { label: 'Horizon', value: s.horizon_text ?? s.horizon.join(', ') },
            { label: 'Demand', value: formatNumber(s.demand_total), unit: 'units' },
            { label: 'Production', value: formatNumber(s.production_total), unit: 'units' },
            { label: 'Shortfall', value: formatNumber(s.shortfall_total), unit: 'units' },
            { label: 'Fill rate', value: formatPercent(s.fill_pct), unit: 'of demand' },
            { label: 'Overtime', value: formatNumber(s.overtime_person_hours), unit: 'person-hours' },
          ]}
        />
      </XCard>

      <XCard title="By month" level={3}>
        <XTable
          caption="Units by month"
          columns={[
            { key: 'month', header: 'Month' },
            ...fields.map((f) => ({ key: f.key, header: f.header, align: 'right' as const, render: (row: (typeof months)[number]) => formatNumber(row[f.key]) })),
          ]}
          rows={months}
          rowKey={(r) => r.month}
        />
      </XCard>

      <FillByMonthChart summary={s} />

      <XCard title="Additional manpower (peak month, by plant)" level={3}>
        <KeyValueTable
          caption="Additional manpower at the peak month"
          labelHeader="Plant"
          rows={Object.entries(s.additional_mp_peak).map(([plant, v]) => ({ label: plant, value: formatNumber(v, 1), unit: 'people' }))}
        />
      </XCard>

      <XCard title="SKUs at zero days of cover" level={3}>
        <KeyValueTable
          caption="SKUs at zero days of cover, by month"
          labelHeader="Month"
          rows={Object.entries(s.skus_at_zero_days).map(([m, v]) => ({ label: m, value: formatNumber(v), unit: 'SKUs' }))}
        />
      </XCard>

      {s.checks ? (
        <XCard title="Solver checks" level={3}>
          <XTable
            caption="Solver checks"
            columns={[
              { key: 'id', header: 'Check' },
              { key: 'status', header: 'Result', render: (r: { id: string; status: string }) => <XBadge tone={checkTone(r.status)}>{checkLabel(r.status)}</XBadge> },
            ]}
            rows={Object.entries(s.checks).map(([id, status]) => ({ id, status }))}
            rowKey={(r) => r.id}
          />
        </XCard>
      ) : null}

      {Object.keys(s.material).length > 0 ? (
        <XCard title="Material" level={3}>
          <MaterialBanner />
          <KeyValueTable
            caption="Material summary"
            rows={Object.entries(s.material).map(([k, v]) => ({ label: MATERIAL_LABELS[k] ?? humanize(k), value: formatNumber(v), unit: 'components' }))}
          />
        </XCard>
      ) : null}

      {s.provenance ? (
        <details className="provenance">
          <summary>Where these numbers come from</summary>
          <ul>
            {Object.entries(s.provenance).map(([k, v]) => (
              <li key={k}>
                {humanize(k)}: {v}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </>
  );
}
