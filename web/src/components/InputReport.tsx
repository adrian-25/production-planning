/*
 * Kind: component
 * Purpose: everything known about one input workbook, in tabs: the validation result, the Run_Control rows nobody has confirmed,
 *          the Input_Checks counts by priority, and the contents (horizon, SKU, demand and policy figures).
 * Used by: InputsScreen.
 */
import { api } from '../api/endpoints';
import { useQuery } from '../hooks/useQuery';
import { XTabs } from '../ui';
import { InputChecks } from './InputChecks';
import { InputContents } from './InputContents';
import { InputUnconfirmed } from './InputUnconfirmed';
import { QueryBoundary } from './QueryBoundary';
import { SyntheticBadge } from './SyntheticBadge';
import { ValidationView } from './ValidationView';

export function InputReport({ path }: { path: string }) {
  const validate = useQuery(`validate:${path}`, () => api.validateInput(path));
  const inspect = useQuery(`inspect:${path}`, () => api.inspectInput(path));
  return (
    <>
      {inspect.data?.synthetic ? (
        <p data-testid="synthetic-flag">
          <SyntheticBadge /> The file says its data is synthetic: not for a real planning decision.
        </p>
      ) : null}
    <XTabs
      label="Input check results"
      tabs={[
        { id: 'validation', label: 'Validation', content: <QueryBoundary query={validate} loadingLabel="Checking the input…">{(v) => <ValidationView result={v} />}</QueryBoundary> },
        { id: 'unconfirmed', label: 'Unconfirmed settings', content: <QueryBoundary query={inspect} loadingLabel="Reading the input…">{(i) => <InputUnconfirmed info={i} />}</QueryBoundary> },
        { id: 'checks', label: 'Input checks', content: <QueryBoundary query={inspect} loadingLabel="Reading the input…">{(i) => <InputChecks info={i} />}</QueryBoundary> },
        { id: 'contents', label: 'Contents', content: <QueryBoundary query={inspect} loadingLabel="Reading the input…">{(i) => <InputContents info={i} />}</QueryBoundary> },
      ]}
    />
    </>
  );
}
