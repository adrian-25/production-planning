import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ME_APPROVER, ME_PLANNER, ME_VIEWER, APPROVAL_OTHER, APPROVAL_OWN } from '../test/fixtures';
import { renderApp } from '../test/render';
import { GENERIC_SIGN_IN_ERROR } from './SignInScreen';

describe('sign in', () => {
  it('shows the sign-in form with the Prototype footer when nobody is signed in', async () => {
    renderApp('/runs', null);
    expect(await screen.findByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument();
    expect(screen.getByLabelText('Username')).toBeInTheDocument();
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password');
    expect(screen.getByText('Prototype')).toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument();
  });

  it('uses the split layout, names the app, and sets the page title', async () => {
    renderApp('/runs', null);
    await screen.findByRole('heading', { level: 1, name: 'Sign in' });
    expect(screen.getByText('Production Planning')).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(3);
    expect(screen.queryByText(/Microsoft/)).not.toBeInTheDocument();
    expect(document.title).toBe('Sign in - Production Planning');
  });

  it('shows a spinner while the session is being checked', () => {
    renderApp('/runs', null);
    expect(screen.getByText('Checking your session…')).toBeInTheDocument();
  });

  it('signs in through the API and lands on Inputs; nothing about the user goes into browser storage', async () => {
    const { api, user } = renderApp('/', null, { 'POST /auth/login': { json: ME_PLANNER }, 'GET /inputs': { json: [] } });
    await user.type(await screen.findByLabelText('Username'), '  planner1 ');
    await user.type(screen.getByLabelText('Password'), 'secret-value');
    await user.click(screen.getByTestId('signin-submit'));
    expect(await screen.findByRole('heading', { level: 1, name: 'Upload and check' })).toBeInTheDocument();
    const login = api.callsTo('POST /auth/login')[0]!;
    expect(login.body).toEqual({ username: 'planner1', password: 'secret-value' });
    expect(login.headers.get('x-requested-with')).toBe('moz-web');
    expect(login.init.credentials).toBe('same-origin');
    expect(JSON.stringify({ ...window.sessionStorage })).not.toContain('secret-value');
    expect(window.sessionStorage.length).toBe(0);
  });

  it('answers a wrong password with one generic message and clears the password', async () => {
    const { user } = renderApp('/', null, { 'POST /auth/login': { status: 401, json: { detail: 'Invalid credentials' } } });
    await user.type(await screen.findByLabelText('Username'), 'someone');
    await user.type(screen.getByLabelText('Password'), 'wrong');
    await user.click(screen.getByTestId('signin-submit'));
    expect(await screen.findByTestId('signin-error')).toHaveTextContent(GENERIC_SIGN_IN_ERROR);
    expect(screen.getByLabelText('Password')).toHaveValue('');
    expect(screen.getByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument();
  });

  it('shows the API message when there were too many attempts', async () => {
    const { user } = renderApp('/', null, { 'POST /auth/login': { status: 429, json: { detail: 'Too many attempts. Try again later.' } } });
    await user.type(await screen.findByLabelText('Username'), 'someone');
    await user.type(screen.getByLabelText('Password'), 'x');
    await user.click(screen.getByTestId('signin-submit'));
    expect(await screen.findByTestId('signin-error')).toHaveTextContent('Too many attempts. Try again later.');
  });

  it('says so when the server cannot be reached', async () => {
    const { user } = renderApp('/', null);
    await user.type(await screen.findByLabelText('Username'), 'a');
    await user.type(screen.getByLabelText('Password'), 'b');
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError('offline'));
    await user.click(screen.getByTestId('signin-submit'));
    expect(await screen.findByTestId('signin-error')).toHaveTextContent(/cannot reach the server/i);
  });
});

describe('the app around the screens', () => {
  it('goes back to the sign-in screen when any call answers 401', async () => {
    renderApp('/runs', ME_APPROVER, { 'GET /runs': { status: 401, json: { detail: 'Not signed in' } }, 'GET /jobs': { json: [] } });
    expect(await screen.findByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument();
  });

  it('signs out through the API and shows the sign-in screen', async () => {
    const { api, user } = renderApp('/inputs', ME_APPROVER);
    await user.click(await screen.findByTestId('sign-out'));
    expect(await screen.findByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument();
    expect(api.callsTo('POST /auth/logout')).toHaveLength(1);
  });

  it.each(['/inputs', '/runs', '/run', '/compare', '/changes', '/approvals', '/audit', '/nowhere'])('%s has the navigation, one h1 and the Prototype footer', async (path) => {
    renderApp(path, ME_VIEWER);
    expect(await screen.findAllByRole('heading', { level: 1 })).toHaveLength(1);
    expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument();
    expect(screen.getByText('Prototype')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open assistant' })).toBeInTheDocument();
  });

  it('shows the signed-in name and role, and hides Audit from a role without audit access', async () => {
    renderApp('/inputs', { ...ME_VIEWER, permissions: [] });
    expect(await screen.findByText('Viewer One')).toBeInTheDocument();
    expect(screen.getByText('Viewer')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Audit' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Approvals' })).toBeInTheDocument();
  });

  it('shows a count badge on Approvals', async () => {
    renderApp('/inputs', ME_APPROVER, { 'GET /approvals': { json: [APPROVAL_OTHER, APPROVAL_OWN] } });
    const badge = await screen.findByTestId('approvals-count');
    expect(badge).toHaveTextContent('2');
    expect(within(screen.getByRole('link', { name: /Approvals/ })).getByText(/waiting/)).toBeInTheDocument();
  });

  it('redirects / to Inputs and has a page for unknown addresses', async () => {
    renderApp('/', ME_VIEWER);
    expect(await screen.findByRole('heading', { level: 1, name: 'Upload and check' })).toBeInTheDocument();
  });

  it('shows a not-found page with a way back', async () => {
    renderApp('/nowhere', ME_VIEWER);
    expect(await screen.findByRole('heading', { level: 1, name: 'Page not found' })).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'Inputs' })).toHaveLength(1);
  });

  it('moves focus to the content when the page changes', async () => {
    const { user } = renderApp('/inputs', ME_VIEWER);
    await screen.findByRole('heading', { level: 1, name: 'Upload and check' });
    await user.click(screen.getAllByRole('link', { name: 'Runs' })[0]!);
    await screen.findByRole('heading', { level: 1, name: 'Runs' });
    await waitFor(() => expect(document.getElementById('main')).toHaveFocus());
  });
});
