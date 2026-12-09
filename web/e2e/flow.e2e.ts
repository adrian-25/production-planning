/*
 * One end-to-end test of the guided flow: 1 Upload and check -> 2 Run -> 3 Plan (with the assistant sidebar) -> 4 What-if.
 * It signs in as the demo approver (who starts a run directly), checks the synthetic December input, starts a PREVIEW run of it
 * (about 15 seconds, writes one small run folder under runs/), opens the plan and its fill-rate chart, and reaches the what-if step.
 * It does not call the language model: proposing a what-if needs the assistant, which is covered by the evals.
 */
import { demoPassword, expect, test } from './pages';

test.describe('guided flow', () => {
  test.skip(!demoPassword && !process.env.CI, 'Set E2E_PASSWORD (the local demo password from docs/RUN_LOCAL.md) to run the flow.');

  test('upload and check, run, plan with the assistant, what-if @smoke', async ({ page, signedIn }) => {
    test.setTimeout(180_000);
    await signedIn('demo_approver');
    const stepper = page.getByTestId('flow-stepper');

    // 1 Upload and check
    await expect(page.getByRole('heading', { level: 1, name: 'Upload and check' })).toBeVisible();
    await expect(stepper.getByRole('link', { name: /Upload and check/ })).toHaveAttribute('aria-current', 'step');
    await page.getByRole('button', { name: 'Show check results for SYNTHETIC_Dec26_input.xlsx', exact: true }).first().click();
    await expect(page.getByText('No errors: this input can be used')).toBeVisible({ timeout: 60_000 });
    await page.getByTestId('flow-next-link').click();

    // 2 Run (a preview, so it takes seconds)
    await expect(page.getByRole('heading', { level: 1, name: 'Run' })).toBeVisible();
    await page.getByLabel('Input', { exact: true }).selectOption('fixtures/inputs/SYNTHETIC_Dec26_input.xlsx');
    await page.getByLabel('Mode').selectOption('unconstrained');
    await page.getByLabel(/Preview run/).check();
    const runName = `e2e_flow_${Date.now()}`;
    await page.getByLabel('Run name (optional)').fill(runName);
    await page.getByTestId('start-run-submit').click();
    await page.getByRole('button', { name: 'Approve and start' }).click();
    const job = page.getByRole('row', { name: new RegExp(runName) });
    await expect(job).toContainText('Finished', { timeout: 120_000 });
    await page.getByTestId('flow-next-link').click();

    // 3 Plan, with the assistant sidebar
    await expect(page.getByRole('heading', { level: 1, name: 'Plan' })).toBeVisible();
    await expect(page.getByTestId('kpi-fill')).toBeVisible();
    await expect(page.getByTestId('fill-chart')).toBeVisible();
    await page.getByRole('button', { name: 'Open assistant' }).click();
    await expect(page.getByRole('complementary', { name: 'Planning assistant' })).toBeVisible();
    await page.getByRole('button', { name: 'Collapse' }).click();
    await page.getByTestId('flow-next-link').click();

    // 4 What-if
    await expect(page.getByRole('heading', { level: 1, name: 'What-if' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'How a what-if works' })).toBeVisible();
    await expect(stepper.getByRole('link', { name: /What-if/ })).toHaveAttribute('aria-current', 'step');
    await expect(page.getByTestId('flow-next-link')).toHaveCount(0);
  });

  test('assistant panel: open, send a message, see the approval card @smoke', async ({ page, signedIn }) => {
    // Only the assistant's two calls are stubbed (no model run); sign-in, the shell and the approval card are the real app.
    await page.route('**/api/assistant/sessions', (route) =>
      route.request().method() === 'POST' ? route.fulfill({ json: { id: 'e2e-session', role: 'approver', input_path: 'fixtures/inputs/SYNTHETIC_Dec26_input.xlsx' } }) : route.continue(),
    );
    const sse = (event: string, data: object) => ['event: ' + event, 'data: ' + JSON.stringify(data), '', ''].join('\n');
    await page.route('**/api/assistant/sessions/*/messages', (route) =>
      route.fulfill({
        contentType: 'text/event-stream',
        body:
          sse('text', { text: ['I can change that receipt. It needs an approver:', '', '1. Move the receipt', '2. Re-run the plan'].join('\n') }) +
          sse('approval_requested', { id: 'e2e-approval', kind: 'apply_changes', description: 'Material_Master G10: receipt moved by one month' }) +
          sse('end', {}),
      }),
    );
    await signedIn('demo_approver');
    const panel = page.getByTestId('assistant-panel');
    await page.getByRole('button', { name: 'Open assistant' }).click();
    await expect(panel).toBeVisible();
    await expect(page.getByTestId('assistant-state')).toHaveText('Ready');
    await page.getByTestId('assistant-input').fill('Raw material G10 is a month late');
    await page.getByTestId('assistant-send').click();
    await expect(panel.locator('.chat--user')).toContainText('Raw material G10 is a month late');
    await expect(panel.locator('.chat--assistant li')).toHaveCount(2);
    await expect(panel.getByTestId('approval-card')).toContainText('Waiting for an approver');
    await expect(page.getByTestId('assistant-state')).toHaveText('Waiting for approval');
    await expect(panel.locator('svg.orb').first()).toHaveAttribute('data-orb-state', 'approval');
  });
});
