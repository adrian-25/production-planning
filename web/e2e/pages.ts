/*
 * Page objects for the end-to-end journeys: every selector (accessible role, label or data-testid) lives here, not in the specs.
 */
import { expect, test as base, type Locator, type Page } from '@playwright/test';

export class SignInPage {
  readonly username: Locator;
  readonly password: Locator;
  readonly submit: Locator;
  readonly error: Locator;
  constructor(private readonly page: Page) {
    this.username = page.getByLabel('Username');
    this.password = page.getByLabel('Password');
    this.submit = page.getByTestId('signin-submit');
    this.error = page.getByTestId('signin-error');
  }
  async open() {
    await this.page.goto('/');
    await expect(this.page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible();
  }
  async signIn(username: string, password: string) {
    await this.username.fill(username);
    await this.password.fill(password);
    await this.submit.click();
  }
}

export class RunDetailPage {
  constructor(private readonly page: Page) {}
  async open(run: string) {
    await this.page.goto(`/run?run=${encodeURIComponent(run)}`);
    await expect(this.page.getByRole('heading', { level: 1, name: 'Plan' })).toBeVisible();
    await expect(this.tile('fill')).toBeVisible();
  }
  tile(id: string): Locator {
    return this.page.getByTestId(`kpi-${id}`);
  }
  get tiles(): Locator {
    return this.page.getByRole('list', { name: 'Key figures' }).getByRole('listitem');
  }
  card(title: string): Locator {
    return this.page.getByRole('region', { name: title });
  }
  async toggleTable(title: string) {
    await this.card(title).getByTestId('chart-table-toggle').click();
  }
}

export class Shell {
  readonly nav: Locator;
  readonly signOut: Locator;
  readonly history: Locator;
  readonly assistantOpen: Locator;
  constructor(page: Page) {
    this.nav = page.getByRole('navigation', { name: 'Main' });
    this.signOut = page.getByRole('button', { name: 'Sign out' });
    this.history = this.nav.getByText('History', { exact: true });
    this.assistantOpen = page.getByRole('button', { name: 'Open assistant' });
  }
}

/** The local demo password comes from the environment, never from a file. */
export const demoPassword = process.env.E2E_PASSWORD ?? '';

export const test = base.extend<{ signedIn: (user: string) => Promise<void> }>({
  signedIn: async ({ page }, provide) => {
    await provide(async (user: string) => {
      const signIn = new SignInPage(page);
      await signIn.open();
      await signIn.signIn(user, demoPassword);
      await expect(new Shell(page).nav).toBeVisible();
    });
  },
});

export { expect };
