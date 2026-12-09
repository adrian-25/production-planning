/*
 * Kind: screen
 * Purpose: Runs. Lists the runs grouped by name (full or preview), starts a run (approver approves, planner waits for approval)
 *          and shows the job list with each running job's stage and elapsed time (refreshed every 3 seconds while any job is active).
 * Used by: App (route /runs).
 */
import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/endpoints';
import { JobsTable } from '../components/JobsTable';
import { QueryBoundary } from '../components/QueryBoundary';
import { RunKindBadge } from '../components/RunKindBadge';
import { StartRunForm } from '../components/StartRunForm';
import { SyntheticBadge } from '../components/SyntheticBadge';
import { useAppData } from '../hooks/useAppData';
import { useQuery } from '../hooks/useQuery';
import { baseName, formatDuration } from '../lib/format';
import { isSyntheticName, modeLabel } from '../lib/labels';
import { groupRuns, type RunGroup } from '../lib/runs';
import { XCard, XPageTitle, XTable, type XColumn } from '../ui';

const columns: XColumn<RunGroup>[] = [
  { key: 'name', header: 'Run', render: (g) => g.displayName },
  { key: 'kind', header: 'Type', render: (g) => <RunKindBadge kind={g.kind} /> },
  {
    key: 'input',
    header: 'Input',
    render: (g) => (g.input ? <>{baseName(g.input)} {isSyntheticName(baseName(g.input)) ? <SyntheticBadge /> : null}</> : ''),
  },
  { key: 'seconds', header: 'Solve time', render: (g) => (g.seconds === null ? '' : formatDuration(g.seconds)) },
  {
    key: 'open',
    header: 'Open',
    render: (g) => (
      <span className="link-row">
        {g.modes.map((m) => (
          <Link key={m.run} to={`/run?run=${encodeURIComponent(m.run)}`}>
            {modeLabel(m.mode)}
          </Link>
        ))}
      </span>
    ),
  },
];

export function RunsScreen() {
  const runs = useQuery('runs', api.listRuns);
  // The job list is polled for the whole app (every 3 seconds while a job is active); when the last active job finishes, refresh the run list.
  const { jobs, activeJobs } = useAppData();
  const hasActive = activeJobs.length > 0;
  const wasActive = useRef(false);
  const reloadRuns = runs.reload;

  useEffect(() => {
    if (wasActive.current && !hasActive) void reloadRuns();
    wasActive.current = hasActive;
  }, [hasActive, reloadRuns]);

  const refreshAll = () => {
    void jobs.reload();
    void runs.reload();
  };

  return (
    <>
      <XPageTitle title="Runs" subtitle="Start a run and read its output." />
      <StartRunForm onStarted={refreshAll} />
      <XCard title="Jobs">
        <QueryBoundary query={jobs} loadingLabel="Loading jobs…">{(rows) => <JobsTable jobs={rows} />}</QueryBoundary>
      </XCard>
      <XCard title="Runs">
        <QueryBoundary query={runs} loadingLabel="Loading runs…">
          {(rows) => <XTable caption="Runs" hideCaption columns={columns} rows={groupRuns(rows)} rowKey={(g) => g.name} emptyText="No runs yet." />}
        </QueryBoundary>
      </XCard>
    </>
  );
}
