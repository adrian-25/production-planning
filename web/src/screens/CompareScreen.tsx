/*
 * Kind: screen
 * Purpose: Compare. Pick a "before" and an "after" run of the same plan mode and see the headline changes, the tables and any notes
 *          the API returns. A mismatch of modes is refused here and again by the API.
 * Used by: App (route /compare).
 */
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/endpoints';
import type { CompareResult } from '../api/types';
import { CompareTables } from '../components/CompareTables';
import { QueryBoundary } from '../components/QueryBoundary';
import { useQuery } from '../hooks/useQuery';
import { runOptionLabel } from '../lib/runs';
import { XButton, XCard, XInput, XPageTitle, XSelect, XSpinner, useToast } from '../ui';

export function CompareScreen() {
  const toast = useToast();
  const runs = useQuery('runs-for-compare', api.listRuns);
  const [params] = useSearchParams();
  const [before, setBefore] = useState(params.get('before') ?? '');
  const [after, setAfter] = useState(params.get('after') ?? '');
  const [labelBefore, setLabelBefore] = useState('');
  const [labelAfter, setLabelAfter] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CompareResult | null>(null);

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    setResult(null);
    const res = await api.compare(before, after, labelBefore.trim(), labelAfter.trim());
    setBusy(false);
    if (res.error || !res.data) {
      toast.error(res.error?.message ?? 'The comparison failed.');
      return;
    }
    setResult(res.data);
  };

  // Opened with ?before=&after= (for example by the assistant): show that comparison without another click.
  const auto = useRef(false);
  useEffect(() => {
    if (auto.current || !before || !after) return;
    auto.current = true;
    void submit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <>
      <XPageTitle title="Compare" subtitle="Before and after, for two runs of the same plan mode." />
      <XCard title="Choose two runs">
        <QueryBoundary query={runs} loadingLabel="Loading runs…">
          {(rows) => {
            const beforeRun = rows.find((r) => r.run === before);
            const afterOptions = rows.filter((r) => !beforeRun || r.mode === beforeRun.mode);
            const mismatch = Boolean(beforeRun) && !afterOptions.some((r) => r.run === after) && after !== '';
            return (
              <form onSubmit={(e) => void submit(e)} className="form-grid">
                <XSelect
                  label="Before"
                  placeholder="Choose the before run"
                  value={before}
                  onChange={(e) => {
                    setBefore(e.target.value);
                    setAfter('');
                  }}
                  options={rows.map((r) => ({ value: r.run, label: runOptionLabel(r) }))}
                />
                <XSelect
                  label="After"
                  placeholder="Choose the after run"
                  value={after}
                  onChange={(e) => setAfter(e.target.value)}
                  hint={beforeRun ? 'Only runs with the same plan mode as the before run are offered.' : undefined}
                  options={afterOptions.map((r) => ({ value: r.run, label: runOptionLabel(r), disabled: r.run === before }))}
                />
                <XInput label="Label for before (optional)" value={labelBefore} maxLength={60} onChange={(e) => setLabelBefore(e.target.value)} />
                <XInput label="Label for after (optional)" value={labelAfter} maxLength={60} onChange={(e) => setLabelAfter(e.target.value)} />
                <XButton type="submit" loading={busy} disabled={!before || !after || mismatch} data-testid="compare-submit">
                  Compare
                </XButton>
              </form>
            );
          }}
        </QueryBoundary>
      </XCard>

      {busy ? <XSpinner label="Comparing…" /> : null}
      {result?.error ? (
        <p className="inline-error" role="alert" data-testid="compare-error">
          {result.error}
        </p>
      ) : null}
      {result && !result.error ? <CompareTables result={result} /> : null}
    </>
  );
}
