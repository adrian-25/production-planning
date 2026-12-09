import { RunDetailPage, Shell, SignInPage, demoPassword, expect, test } from './pages';

const CONSTRAINED = 'nov_reference/constrained';
const UNCONSTRAINED = 'nov_reference/unconstrained';

test.describe('sign-in @smoke', () => {
  test('shows the split sign-in, and a wrong password gets one generic message', async ({ page }) => {
    const signIn = new SignInPage(page);
    await signIn.open();
    await expect(page).toHaveTitle('Sign in - Production Planning');
    await expect(page.getByRole('navigation', { name: 'Main' })).toHaveCount(0);
    await signIn.signIn('nobody_e2e_unknown', 'not-the-password');
    await expect(signIn.error).toContainText('Sign-in failed. Check your username and password and try again.');
    await expect(signIn.password).toHaveValue('');
  });

  test('the API health check answers without a login', async ({ request }) => {
    const res = await request.get('/api/health');
    expect(res.status()).toBe(200);
    expect(await res.json()).toMatchObject({ status: 'ok', database: 'ok', solver_pinned: true });
  });
});

test.describe('signed-in journeys', () => {
  test.beforeAll(() => {
    // In CI a missing password must fail the run, not skip the journeys and report green.
    if (process.env.CI && !demoPassword) throw new Error('E2E_PASSWORD is not set: the signed-in journeys cannot run.');
  });
  test.skip(!demoPassword && !process.env.CI, 'Set E2E_PASSWORD (the local demo password from docs/RUN_LOCAL.md) to run the signed-in journeys.');

  test('a planner signs in, sees the four steps and the History menu, and signs out @smoke', async ({ page, signedIn }) => {
    await signedIn('demo_planner');
    const shell = new Shell(page);
    for (const name of ['Upload and check', 'Run', 'Plan', 'What-if']) {
      await expect(shell.nav.getByRole('link', { name })).toBeVisible();
    }
    await shell.history.click();
    for (const name of ['Runs', 'Compare', 'Changes', 'Approvals', 'Audit']) {
      await expect(shell.nav.getByRole('link', { name })).toBeVisible();
    }
    await expect(page).toHaveTitle(/ - Production Planning$/);
    await shell.signOut.click();
    await expect(page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible();
    await page.goto('/runs');
    await expect(page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible();
  });

  test('the Constrained November reference reproduces 95.90 % and shortfall 1,667,981 @smoke', async ({ page, signedIn }) => {
    await signedIn('demo_planner');
    const run = new RunDetailPage(page);
    await run.open(CONSTRAINED);
    await expect(run.tiles).toHaveCount(8);
    await expect(run.tile('fill')).toContainText('95.90 %');
    await expect(run.tile('shortfall')).toContainText('1,667,981');
  });

  test('the Unconstrained November reference reproduces 96.63 % and shortfall 1,374,132', async ({ page, signedIn }) => {
    await signedIn('demo_planner');
    const run = new RunDetailPage(page);
    await run.open(UNCONSTRAINED);
    await expect(run.tile('fill')).toContainText('96.63 %');
    await expect(run.tile('shortfall')).toContainText('1,374,132');
  });

  test('the fill-rate chart shows the Dashboard figures by month, and the table view holds the same numbers', async ({ page, signedIn }) => {
    await signedIn('demo_planner');
    const run = new RunDetailPage(page);
    await run.open(CONSTRAINED);
    const chart = run.card('Fill rate by month');
    await expect(chart.getByTestId('fill-bar')).toHaveCount(5);
    await expect(chart.getByRole('listitem', { name: 'Nov-26: fill rate 91.2 %' })).toBeVisible();
    await chart.getByTestId('fill-chart-toggle').click();
    await expect(chart.getByRole('table', { name: 'Fill rate by month' })).toContainText('94.3 %');
    await chart.getByTestId('fill-chart-toggle').click();
    await expect(chart.getByTestId('fill-chart')).toBeVisible();
  });

  test('a planner can only request a run; an approver can start one', async ({ page, signedIn }) => {
    await signedIn('demo_planner');
    await page.goto('/runs');
    await expect(page.getByRole('button', { name: 'Request run' })).toBeVisible();
    await new Shell(page).signOut.click();
    await expect(page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible();
    await signedIn('demo_approver');
    await page.goto('/runs');
    await expect(page.getByRole('button', { name: 'Start run' })).toBeVisible();
  });

  test('the assistant opens and collapses', async ({ page, signedIn }) => {
    await signedIn('demo_planner');
    const shell = new Shell(page);
    await shell.assistantOpen.click();
    await expect(page.getByRole('complementary', { name: 'Planning assistant' })).toBeVisible();
    await page.getByRole('button', { name: 'Collapse' }).click();
    await expect(shell.assistantOpen).toBeVisible();
  });

  for (const width of [320, 375, 768]) {
    test(`the run page has no sideways scrolling at ${width} px`, async ({ page, signedIn }) => {
      await page.setViewportSize({ width, height: 900 });
      await signedIn('demo_planner');
      await new RunDetailPage(page).open(CONSTRAINED);
      const [scroll, client] = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
      expect(scroll).toBeLessThanOrEqual(client);
    });
  }
});
