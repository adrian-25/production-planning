/*
 * Kind: component
 * Purpose: the what-if result of an applied change set: for each plan mode that has been run on both the original input and the new
 *          version, the before / after comparison and, for full runs, the materials that limit the new plan with the solver's own
 *          "units released if fixed alone". Says plainly which run is still missing. Nothing is calculated here.
 * Used by: ChangeDetailPanel.
 */
import { Link } from 'react-router-dom';
import { api } from '../api/endpoints';
import type { WhatIfPair } from '../api/types';
import { useQuery } from '../hooks/useQuery';
import { formatNumber } from '../lib/format';
import { modeLabel } from '../lib/labels';
import { runDisplayName } from '../lib/runs';
import { XCard, XTable } from '../ui';
import { BeforeAfterChart } from './BeforeAfterChart';
import { CompareTables } from './CompareTables';
import { MaterialBanner } from './MaterialBanner';
import { QueryBoundary } from './QueryBoundary';

function runLink(run: string, label: string) {
  return <Link to={`/run?run=${encodeURIComponent(run)}`}>{label}</Link>;
}

function Pair({ pair, chart }: { pair: WhatIfPair; chart: boolean }) {
  const preview = pair.before_kind === 'preview' || pair.after_kind === 'preview';
  return (
    <XCard title={`${modeLabel(pair.mode)} plan: before and after`} level={3} data-testid={`whatif-${pair.mode}`}>
      <p className="link-row">
        {runLink(pair.before_run, `Before: ${runDisplayName(pair.before_run.split('/')[0] ?? '')}`)}
        {runLink(pair.after_run, `After: ${runDisplayName(pair.after_run.split('/')[0] ?? '')}`)}
        <Link to={`/compare?before=${encodeURIComponent(pair.before_run)}&after=${encodeURIComponent(pair.after_run)}`}>Open in Compare</Link>
      </p>
      {chart ? <BeforeAfterChart compare={pair.compare} /> : null}
      <CompareTables result={pair.compare} />
      {pair.after_bottlenecks && pair.after_bottlenecks.length > 0 ? (
        <XCard title="Materials that limit the new plan" level={4}>
          <MaterialBanner />
          <XTable
            caption="Materials that limit the new plan"
            hideCaption
            dense
            columns={[
              { key: 'code', header: 'RM/PM code' },
              { key: 'description', header: 'Description', render: (b) => String(b.description ?? '') },
              { key: 'released', header: 'Units released if fixed alone (solver test)', align: 'right', render: (b) => formatNumber(b.released_if_fixed_alone) },
            ]}
            rows={pair.after_bottlenecks}
            rowKey={(b) => b.code}
          />
        </XCard>
      ) : null}
      {preview ? (
        <p className="notice" role="note" data-testid="whatif-preview-note">
          At least one side is a preview run, so the lost-units causes and the limiting materials are not shown. Start a full run on both inputs to see them.
        </p>
      ) : null}
    </XCard>
  );
}

export function WhatIfResult({ id }: { id: string }) {
  const result = useQuery(`change-result:${id}`, () => api.getChangeResult(id));
  return (
    <section aria-label="What-if result" data-testid="whatif-result">
      <h3>What-if result</h3>
      <QueryBoundary query={result} loadingLabel="Looking for runs on the original input and the new version…">
        {(r) => (
          <>
            {r.state === 'no_runs' ? (
              <p className="notice" role="note" data-testid="whatif-no-runs">
                No run has been made yet on the original input or on the new version. Start a run on each from the <Link to="/runs">Runs screen</Link>, then come back here.
              </p>
            ) : null}
            {r.missing.map((m) => (
              <p key={m.mode} className="notice" role="note" data-testid="whatif-missing">
                There is a {modeLabel(m.mode)} run on one input but not on the {m.needs}. Run it from the <Link to="/runs">Runs screen</Link> to see the before and after.
              </p>
            ))}
            {r.pairs.map((p) => (
              <Pair key={p.mode} pair={p} chart={p.mode === (r.pairs.find((x) => x.mode === 'constrained') ?? r.pairs[0])?.mode} />
            ))}
          </>
        )}
      </QueryBoundary>
    </section>
  );
}
