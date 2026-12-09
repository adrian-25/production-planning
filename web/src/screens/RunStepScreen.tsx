/*
 * Kind: screen
 * Purpose: Step 2 of the guided flow, "Run". Starts a solver run (an approver's confirmation starts it; a planner's request waits for
 *          an approver), shows the stage and elapsed time of the jobs in progress, and offers the finished plan as the next step.
 *          The full list of runs and jobs is under History > Runs.
 * Used by: App (route /start).
 */
import { Link } from 'react-router-dom';
import { FlowNext } from '../components/FlowNext';
import { FlowStepper } from '../components/FlowStepper';
import { JobsTable } from '../components/JobsTable';
import { QueryBoundary } from '../components/QueryBoundary';
import { StartRunForm } from '../components/StartRunForm';
import { useAppData } from '../hooks/useAppData';
import { jobRunIds } from '../lib/runs';
import { XCard, XPageTitle } from '../ui';

export function RunStepScreen() {
  const { jobs } = useAppData();
  const recent = (jobs.data ?? []).slice(0, 3);
  const finished = (jobs.data ?? []).find((j) => j.status === 'done' && jobRunIds(j).length > 0);
  const firstRun = finished ? jobRunIds(finished)[0] : undefined;

  return (
    <>
      <XPageTitle title="Run" subtitle="Step 2 of 4. Start the solver on a checked input." />
      <FlowStepper current={2} />
      <StartRunForm onStarted={() => void jobs.reload()} />
      <XCard title="Latest jobs">
        <QueryBoundary query={jobs} loadingLabel="Loading jobs…">
          {() => <JobsTable jobs={recent} />}
        </QueryBoundary>
        <p className="flow-note">
          All earlier runs and jobs are under <Link to="/runs">History &gt; Runs</Link>.
        </p>
      </XCard>
      <FlowNext
        current={2}
        nextTo={firstRun ? `/run?run=${encodeURIComponent(firstRun.run)}` : undefined}
        disabledReason={firstRun ? undefined : 'Open a finished run in the next step.'}
      />
    </>
  );
}
