/*
 * Kind: component
 * Purpose: the solver job list with status, who requested and approved each job, timings, errors and links to the finished runs.
 * Used by: RunsScreen.
 */
import { Link } from 'react-router-dom';
import type { Job } from '../api/types';
import { formatDateTime, formatDuration, shortId } from '../lib/format';
import { jobStatusLabel, jobStatusTone, modeLabel } from '../lib/labels';
import { jobRunIds, runDisplayName } from '../lib/runs';
import { JobProgress } from './JobProgress';
import { XBadge, XTable, type XColumn } from '../ui';

const columns: XColumn<Job>[] = [
  { key: 'name', header: 'Run', render: (j) => runDisplayName(j.params.name) },
  { key: 'mode', header: 'Mode', render: (j) => `${modeLabel(j.params.mode)}${j.params.preview ? ', preview' : ''}` },
  { key: 'status', header: 'Status', render: (j) => <XBadge tone={jobStatusTone(j.status)}>{jobStatusLabel(j.status)}</XBadge> },
  { key: 'by', header: 'Requested by', render: (j) => j.requested_by },
  { key: 'approved', header: 'Approved by', render: (j) => j.approved_by ?? '' },
  { key: 'created', header: 'Queued', render: (j) => formatDateTime(j.created) },
  { key: 'time', header: 'Took', render: (j) => (j.result?.seconds !== undefined ? formatDuration(j.result.seconds) : '') },
  {
    key: 'result',
    header: 'Result',
    render: (j) =>
      j.status === 'failed' ? (
        <span className="inline-error" role="alert">
          {j.error ?? 'The job failed.'}
        </span>
      ) : j.status === 'done' ? (
        <span className="link-row">
          {jobRunIds(j).map((r) => (
            <Link key={r.run} to={`/run?run=${encodeURIComponent(r.run)}`}>
              Open {modeLabel(r.mode)}
            </Link>
          ))}
        </span>
      ) : (
        <span title={shortId(j.id)}>
          <JobProgress job={j} />
        </span>
      ),
  },
];

export function JobsTable({ jobs }: { jobs: Job[] }) {
  return <XTable caption="Solver jobs" columns={columns} rows={jobs} rowKey={(j) => j.id} emptyText="No jobs yet." />;
}
