/*
 * Kind: screen
 * Purpose: Inputs. Lists the input workbooks, lets the user open one to see its check results (counts, errors and warnings,
 *          unconfirmed Run_Control rows, Input_Checks by priority), and lets planners upload a new one.
 * Step 1 of the guided flow. Used by: App (route /inputs).
 */
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/endpoints';
import type { InputFile } from '../api/types';
import { FlowNext } from '../components/FlowNext';
import { FlowStepper } from '../components/FlowStepper';
import { InputReport } from '../components/InputReport';
import { QueryBoundary } from '../components/QueryBoundary';
import { SyntheticBadge } from '../components/SyntheticBadge';
import { UploadForm } from '../components/UploadForm';
import { useQuery } from '../hooks/useQuery';
import { formatNumber, formatUnixSeconds } from '../lib/format';
import { isSyntheticName, originLabel } from '../lib/labels';
import { XButton, XCard, XPageTitle, XTable, type XColumn } from '../ui';

export function InputsScreen() {
  const [params, setParams] = useSearchParams();
  const selected = params.get('input');
  const inputs = useQuery('inputs', api.listInputs);

  const select = (path: string) => setParams({ input: path }, { replace: true });
  const selectedFile = inputs.data?.find((i) => i.path === selected);

  const columns: XColumn<InputFile>[] = [
    {
      key: 'name',
      header: 'Input workbook',
      render: (i) => (
        <>
          {i.name} {isSyntheticName(i.name) ? <SyntheticBadge /> : null}
        </>
      ),
    },
    { key: 'origin', header: 'Origin', render: (i) => originLabel(i.origin) },
    { key: 'size', header: 'Size (KB)', align: 'right', render: (i) => formatNumber(i.size_kb) },
    { key: 'modified', header: 'Last changed', render: (i) => formatUnixSeconds(i.modified) },
    {
      key: 'open',
      header: 'Check results',
      render: (i) => (
        <XButton variant={i.path === selected ? 'primary' : 'secondary'} onClick={() => select(i.path)} aria-label={`Show check results for ${i.name}`} aria-pressed={i.path === selected}>
          {i.path === selected ? 'Showing' : 'Show'}
        </XButton>
      ),
    },
  ];

  return (
    <>
      <XPageTitle title="Upload and check" subtitle="Step 1 of 4. Check a monthly input workbook before any run. An input that fails the check cannot be run." />
      <FlowStepper current={1} />
      <XCard title="Input workbooks">
        <QueryBoundary query={inputs} loadingLabel="Loading inputs…">
          {(rows) => <XTable caption="Input workbooks" hideCaption columns={columns} rows={rows} rowKey={(i) => i.path} emptyText="No input workbooks found yet. Upload one below." />}
        </QueryBoundary>
      </XCard>

      {selected ? (
        <XCard
          title={
            <>
              Check results for {selectedFile?.name ?? selected} {selectedFile && isSyntheticName(selectedFile.name) ? <SyntheticBadge /> : null}
            </>
          }
        >
          <InputReport path={selected} />
        </XCard>
      ) : (
        <p>Choose an input above to see its check results.</p>
      )}

      <UploadForm onUploaded={(path) => { void inputs.reload(); select(path); }} />
      <FlowNext current={1} />
    </>
  );
}
