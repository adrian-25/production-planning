/*
 * Kind: component
 * Purpose: Input_Checks rows counted by priority and by type, so the planner sees how much is open.
 * Used by: InputReport.
 */
import type { InspectResult } from '../api/types';
import { formatNumber } from '../lib/format';
import { humanize, priorityLabel } from '../lib/labels';
import { XTable } from '../ui';

export function InputChecks({ info }: { info: InspectResult }) {
  const checks = info.input_checks;
  const byPriority = Object.entries(checks?.by_priority ?? {}).map(([priority, n]) => ({ priority, n }));
  const byType = Object.entries(checks?.by_type_and_priority ?? {}).map(([k, n]) => {
    const [type = '', priority = ''] = k.split('|');
    return { type, priority, n };
  });
  return (
    <>
      <p>{formatNumber(checks?.total)} Input_Checks rows in total.</p>
      <XTable
        caption="Input_Checks by priority"
        columns={[
          { key: 'priority', header: 'Priority', render: (r) => priorityLabel(r.priority) },
          { key: 'n', header: 'Rows', align: 'right', render: (r) => formatNumber(r.n) },
        ]}
        rows={byPriority}
        rowKey={(r) => r.priority}
      />
      <XTable
        caption="Input_Checks by type and priority"
        columns={[
          { key: 'type', header: 'Check type', render: (r) => humanize(r.type) },
          { key: 'priority', header: 'Priority', render: (r) => priorityLabel(r.priority) },
          { key: 'n', header: 'Rows', align: 'right', render: (r) => formatNumber(r.n) },
        ]}
        rows={byType}
        rowKey={(r) => `${r.type}-${r.priority}`}
      />
    </>
  );
}
