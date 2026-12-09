/*
 * Kind: component
 * Purpose: a one-line status under the page content, on every screen, while a solver run is queued or running: which run, its stage
 *          and how long it has taken, with a link to the Runs screen. Hidden when nothing is running.
 * Used by: AppShell.
 */
import { Link } from 'react-router-dom';
import { useAppData } from '../hooks/useAppData';
import { runDisplayName } from '../lib/runs';
import { JobProgress } from './JobProgress';

export function RunStatusBar() {
  const { activeJobs } = useAppData();
  const job = activeJobs[0];
  if (!job) return null;
  const more = activeJobs.length > 1 ? ` and ${activeJobs.length - 1} more` : '';
  return (
    <div className="run-status" role="status" aria-live="polite" data-testid="run-status">
      <strong>Solver run: {runDisplayName(job.params.name)}{more}.</strong> <JobProgress job={job} /> <Link to="/runs">Open Runs</Link>
    </div>
  );
}
