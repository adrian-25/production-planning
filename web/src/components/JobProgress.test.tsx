import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderApp } from '../test/render';
import { JOB_DONE, JOB_QUEUED, ME_VIEWER } from '../test/fixtures';
import type { Job } from '../api/types';
import { JobProgress, elapsedSeconds } from './JobProgress';

const RUNNING: Job = {
  ...JOB_QUEUED,
  id: 'job-0009',
  status: 'running',
  created: '2026-12-03T10:00:00',
  started: '2026-12-03T10:00:05',
  progress: 'Unconstrained plan solved. Writing its workbook, then solving the Constrained plan',
};

afterEach(() => vi.useRealTimers());

describe('elapsedSeconds', () => {
  it('counts from the start time, read as UTC', () => {
    expect(elapsedSeconds(RUNNING, Date.parse('2026-12-03T10:01:05Z'))).toBe(60);
  });
  it('counts from the queue time when the job has not started', () => {
    expect(elapsedSeconds(JOB_QUEUED, Date.parse('2026-12-03T21:47:51Z'))).toBe(10);
  });
  it('never goes negative and gives null for unreadable times', () => {
    expect(elapsedSeconds(RUNNING, Date.parse('2026-12-03T09:00:00Z'))).toBe(0);
    expect(elapsedSeconds({ ...RUNNING, started: 'not a date' }, 0)).toBeNull();
  });
});

describe('JobProgress', () => {
  it('shows the stage and a running clock that keeps counting', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-03T10:02:05Z'));
    render(<JobProgress job={RUNNING} />);
    expect(screen.getByTestId('job-progress')).toHaveTextContent('Writing its workbook, then solving the Constrained plan');
    expect(screen.getByTestId('job-progress')).toHaveTextContent('running 2 min 0 s');
    act(() => {
      vi.advanceTimersByTime(5000);
    });
    expect(screen.getByTestId('job-progress')).toHaveTextContent('running 2 min 5 s');
  });

  it('says a queued job is waiting for the worker', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-03T21:48:41Z'));
    render(<JobProgress job={JOB_QUEUED} />);
    expect(screen.getByTestId('job-progress')).toHaveTextContent('Waiting for the worker to pick it up (queued 1 min 0 s)');
  });

  it('shows "Starting" when a running job has reported no stage yet', () => {
    render(
      <MemoryRouter>
        <JobProgress job={{ ...RUNNING, progress: null }} />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('job-progress')).toHaveTextContent('Starting');
  });
});

describe('run status bar and completion toast', () => {
  it('shows the running run on any screen and announces when it finishes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let calls = 0;
    renderApp('/inputs', ME_VIEWER, {
      'GET /jobs': () => {
        calls += 1;
        return { json: calls < 3 ? [RUNNING] : [{ ...RUNNING, status: 'done', progress: null, result: { name: 'run_a', kind: 'full', seconds: 400, mode: 'both' } }] };
      },
    });
    const bar = await screen.findByTestId('run-status');
    expect(bar).toHaveTextContent('Solver run: run_a');
    expect(bar).toHaveTextContent('Writing its workbook');
    // The poll switches from the idle 15 s to the active 3 s rate after the first answer, so give it a few rounds.
    for (let i = 0; i < 4 && calls < 3; i += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3100);
      });
    }
    expect(await screen.findByText(/Run run_a finished/)).toBeInTheDocument();
    expect(screen.queryByTestId('run-status')).not.toBeInTheDocument();
  });

  it('does not announce jobs that were already finished when the app opened', async () => {
    renderApp('/inputs', ME_VIEWER, { 'GET /jobs': { json: [JOB_DONE] } });
    await screen.findByRole('navigation', { name: 'Main' });
    expect(screen.queryByText(/finished\. Open it/)).not.toBeInTheDocument();
    expect(screen.queryByTestId('run-status')).not.toBeInTheDocument();
  });
});
