/*
 * Kind: screen
 * Purpose: Run detail (?run=name/mode). Shows the KPIs and tables from the run summary, a sheet viewer for full runs and a download
 *          button for the workbook. Preview runs show their summary only and are labelled as such.
 * Step 3 of the guided flow. Used by: App (route /run).
 */
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/endpoints';
import { FlowNext } from '../components/FlowNext';
import { FlowStepper } from '../components/FlowStepper';
import { QueryBoundary } from '../components/QueryBoundary';
import { RunKindBadge } from '../components/RunKindBadge';
import { RunKpis } from '../components/RunKpis';
import { SheetViewer } from '../components/SheetViewer';
import { useQuery } from '../hooks/useQuery';
import { modeLabel } from '../lib/labels';
import { runDisplayName, runOptionLabel } from '../lib/runs';
import { XButton, XCard, XPageTitle, XSelect } from '../ui';

export function RunDetailScreen() {
  const [params, setParams] = useSearchParams();
  const run = params.get('run');
  const runs = useQuery('runs-for-detail', api.listRuns, { silent: run !== null });
  const summary = useQuery(run ? `summary:${run}` : null, () => api.runSummary(run ?? ''));

  const [name = '', mode = ''] = (run ?? '').split('/');
  const title = run ? `${runDisplayName(name)}, ${modeLabel(mode)}` : 'Choose a run';

  return (
    <>
      <XPageTitle title="Plan" subtitle={<>Step 3 of 4. {title}. Ask the assistant about this plan on the right.</>} />
      <FlowStepper current={3} />
      <XCard title="Choose a run">
        <QueryBoundary query={runs} loadingLabel="Loading runs…">
          {(rows) => (
            <XSelect
              label="Run"
              placeholder="Choose a run"
              value={run ?? ''}
              onChange={(e) => setParams(e.target.value ? { run: e.target.value } : {}, { replace: true })}
              options={rows.map((r) => ({ value: r.run, label: runOptionLabel(r) }))}
            />
          )}
        </QueryBoundary>
      </XCard>

      {run ? (
        <QueryBoundary query={summary} loadingLabel="Loading the run summary…">
          {(response) => (
            <>
              <p className="badge-row">
                <RunKindBadge kind={response.kind} />
                {response.kind === 'full' ? (
                  <XButton href={api.downloadUrl(run)} variant="secondary" data-testid="download-workbook">
                    Download the output workbook
                  </XButton>
                ) : null}
              </p>
              <RunKpis response={response} />
              {response.kind === 'full' ? (
                <XCard title="Sheets">
                  <SheetViewer run={run} />
                </XCard>
              ) : (
                <p data-testid="no-sheets">A preview run has no workbook, so there are no sheets to read and nothing to download. Run it as a full run to get them.</p>
              )}
            </>
          )}
        </QueryBoundary>
      ) : (
        <p>Choose a run above, or finish a run in step 2.</p>
      )}
      <FlowNext current={3} />
    </>
  );
}
