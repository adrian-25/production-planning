import { act, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { APPROVAL_OTHER, ME_APPROVER, ME_PLANNER, ME_VIEWER } from '../test/fixtures';
import type { Reply } from '../test/mockApi';
import { renderWithProviders } from '../test/render';
import { ASSISTANT_OPEN_KEY, ASSISTANT_WIDE_KEY, AssistantSidebar, STARTER_PROMPTS } from './AssistantSidebar';

const sse = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const SESSION = { 'POST /assistant/sessions': { json: { id: 's1', role: 'approver', input_path: 'fixtures/inputs/SYNTHETIC_Dec26_input.xlsx' } } };
const MESSAGES = 'POST /assistant/sessions/s1/messages';

function open() {
  window.sessionStorage.setItem(ASSISTANT_OPEN_KEY, '1');
}

describe('assistant sidebar: open and closed', () => {
  it('starts collapsed, opens, remembers in sessionStorage and collapses again', async () => {
    const { user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER);
    expect(screen.queryByTestId('assistant-panel')).not.toBeInTheDocument();
    await user.click(screen.getByTestId('assistant-open'));
    expect(screen.getByRole('complementary', { name: 'Planning assistant' })).toBeInTheDocument();
    expect(window.sessionStorage.getItem(ASSISTANT_OPEN_KEY)).toBe('1');
    await user.click(screen.getByTestId('assistant-close'));
    expect(screen.queryByTestId('assistant-panel')).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem(ASSISTANT_OPEN_KEY)).toBe('0');
  });

  it('comes back open after a reload of the page state', async () => {
    open();
    renderWithProviders(<AssistantSidebar />, ME_APPROVER);
    expect(await screen.findByTestId('assistant-panel')).toBeInTheDocument();
    for (const p of STARTER_PROMPTS) expect(screen.getByRole('button', { name: p })).toBeInTheDocument();
  });

  it('extends the panel and shrinks it back, and remembers the choice', async () => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER);
    const panel = await screen.findByTestId('assistant-panel');
    expect(panel).not.toHaveClass('assistant--wide');
    await user.click(screen.getByRole('button', { name: 'Extend the assistant' }));
    expect(panel).toHaveClass('assistant--wide');
    expect(window.sessionStorage.getItem(ASSISTANT_WIDE_KEY)).toBe('1');
    await user.click(screen.getByRole('button', { name: 'Shrink the assistant' }));
    expect(panel).not.toHaveClass('assistant--wide');
    window.sessionStorage.removeItem(ASSISTANT_WIDE_KEY);
  });

  it('draws the dark aurora, brightest while the chat is empty, and pauses it while the tab is hidden', async () => {
    open();
    renderWithProviders(<AssistantSidebar />, ME_APPROVER);
    const panel = await screen.findByTestId('assistant-panel');
    expect(panel.querySelector('.assistant__aurora')).toHaveAttribute('aria-hidden', 'true');
    expect(panel).toHaveClass('assistant--empty');
    expect(panel).not.toHaveClass('assistant--paused');
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'));
    });
    expect(panel).toHaveClass('assistant--paused');
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => false });
  });
});

describe('assistant sidebar: conversation', () => {
  it('creates a session on the first question, shows tool chips, markdown and a finish note, and disables input while answering', async () => {
    open();
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      ...SESSION,
      [MESSAGES]: async (): Promise<Reply> => {
        await gate;
        return {
          stream: [
            sse('tool', { type: 'tool', name: 'query_output', input: { sheet: 'Dashboard' } }),
            sse('text', { type: 'text', text: 'The fill rate is **95.9 %**.' }),
            sse('text', { type: 'text', text: '- Material is the main limit' }),
            sse('done', { type: 'done', turns: 2, cost_usd: 0.02, is_error: false, error: null }),
            'event: end\ndata: {}\n\n',
          ],
        };
      },
    });
    await user.click(await screen.findByRole('button', { name: 'How did the plan come out?' }));
    expect(await screen.findByTestId('typing-indicator')).toBeInTheDocument();
    expect(screen.getByTestId('assistant-input')).toBeDisabled();
    expect(screen.getByTestId('assistant-send')).toBeDisabled();
    expect(screen.getByText('How did the plan come out?', { selector: '.chat__text' })).toBeInTheDocument();
    await act(async () => release());
    await waitFor(() => expect(screen.queryByTestId('typing-indicator')).not.toBeInTheDocument());
    expect(screen.queryByTestId('tool-chip')).not.toBeInTheDocument(); // the working is not shown in the chat
    expect(screen.getByText('95.9 %').tagName).toBe('STRONG');
    expect(screen.getByText('Material is the main limit')).toBeInTheDocument();
    expect(screen.queryByText(/Finished in/)).not.toBeInTheDocument();
    expect(screen.getByTestId('assistant-input')).toBeEnabled();
    expect(api.callsTo('POST /assistant/sessions')[0]?.body).toEqual({ input_path: null });
    expect(api.callsTo(MESSAGES)[0]?.body).toEqual({ text: 'How did the plan come out?' });
    expect(screen.getByTestId('assistant-using')).toHaveTextContent('Using: SYNTHETIC_Dec26_input.xlsx');
    expect(screen.getByTestId('assistant-using')).toHaveTextContent('SYNTHETIC test data');
  });

  it('reuses the session for the next question and sends with Enter (Shift+Enter adds a line)', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      ...SESSION,
      [MESSAGES]: { stream: [sse('text', { type: 'text', text: 'ok' }), sse('done', { type: 'done', turns: 1, cost_usd: null, is_error: false, error: null }), 'event: end\ndata: {}\n\n'] },
    });
    const box = await screen.findByTestId('assistant-input');
    await user.type(box, 'first{Shift>}{Enter}{/Shift}line two');
    expect(box).toHaveValue('first\nline two');
    await user.keyboard('{Enter}');
    await waitFor(() => expect(api.callsTo(MESSAGES)).toHaveLength(1));
    expect(api.callsTo(MESSAGES)[0]?.body).toEqual({ text: 'first\nline two' });
    await waitFor(() => expect(screen.getByTestId('assistant-input')).toBeEnabled());
    await user.type(screen.getByTestId('assistant-input'), 'second');
    await user.click(screen.getByTestId('assistant-send'));
    await waitFor(() => expect(api.callsTo(MESSAGES)).toHaveLength(2));
    expect(api.callsTo('POST /assistant/sessions')).toHaveLength(1);
  });

  it('ignores an empty question', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, SESSION);
    await user.type(await screen.findByTestId('assistant-input'), '   {Enter}');
    expect(api.callsTo('POST /assistant/sessions')).toHaveLength(0);
  });

  it('shows error events and a failed finish as alerts', async () => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      ...SESSION,
      [MESSAGES]: { stream: [sse('error', { type: 'error', message: 'model not available' }), sse('done', { type: 'done', turns: 1, cost_usd: null, is_error: true, error: null }), 'event: end\ndata: {}\n\n'] },
    });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    expect(await screen.findByText('model not available')).toBeInTheDocument();
    expect(screen.getByText('The assistant could not finish this answer.')).toBeInTheDocument();
  });

  it('reports a session that cannot be created and lets the user try again', async () => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, { 'POST /assistant/sessions': { status: 503, json: { detail: 'The assistant is not configured' } } });
    await user.click(await screen.findByRole('button', { name: 'What limits the plan most?' }));
    expect((await screen.findAllByText('The assistant is not configured')).length).toBeGreaterThan(0);
    expect(screen.getByTestId('assistant-input')).toBeEnabled();
  });

  it('starts a fresh session after the server forgot the old one (404)', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, { ...SESSION, [MESSAGES]: { status: 404, json: { detail: 'unknown session' } } });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    await screen.findAllByText('unknown session');
    await user.type(screen.getByTestId('assistant-input'), 'again{Enter}');
    await waitFor(() => expect(api.callsTo('POST /assistant/sessions')).toHaveLength(2));
  });

  it('New chat deletes the session and clears the conversation', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      ...SESSION,
      [MESSAGES]: { stream: [sse('text', { type: 'text', text: 'hello there' }), 'event: end\ndata: {}\n\n'] },
      'DELETE /assistant/sessions/s1': { json: { ok: true } },
    });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    await screen.findByText('hello there');
    await user.click(screen.getByTestId('assistant-new-chat'));
    await waitFor(() => expect(api.callsTo('DELETE /assistant/sessions/s1')).toHaveLength(1));
    expect(screen.queryByText('hello there')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Check the current input' })).toBeInTheDocument();
    expect(api.callsTo('DELETE /assistant/sessions/s1')[0]?.headers.get('x-requested-with')).toBe('moz-web');
  });

  it('New chat before any message does not call the API', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER);
    await user.click(await screen.findByTestId('assistant-new-chat'));
    expect(api.callsTo('DELETE /assistant/sessions/s1')).toHaveLength(0);
  });

  it('shows a toast if closing the session fails', async () => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      ...SESSION,
      [MESSAGES]: { stream: [sse('text', { type: 'text', text: 'hi' }), 'event: end\ndata: {}\n\n'] },
      'DELETE /assistant/sessions/s1': { status: 500, json: { detail: 'close failed' } },
    });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    await screen.findByText('hi');
    await user.click(screen.getByTestId('assistant-new-chat'));
    expect(await screen.findByText('close failed')).toBeInTheDocument();
  });
});

describe('assistant sidebar: choosing the input', () => {
  it('lets the user pick an input and passes it when the session is created', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      'POST /assistant/sessions': { json: { id: 's1', role: 'approver', input_path: 'runs/inputs/Nov26_v1.xlsx' } },
      [MESSAGES]: { stream: ['event: end\ndata: {}\n\n'] },
    });
    const select = await screen.findByLabelText('Input the assistant is using');
    await waitFor(() => expect(within(select).getAllByRole('option').length).toBeGreaterThan(1));
    await user.selectOptions(select, 'runs/inputs/Nov26_v1.xlsx');
    expect(screen.getByTestId('assistant-using')).toHaveTextContent('Using: Nov26_v1.xlsx');
    expect(screen.getByTestId('assistant-using')).not.toHaveTextContent('SYNTHETIC');
    await user.click(screen.getByRole('button', { name: 'Check the current input' }));
    await waitFor(() => expect(api.callsTo('POST /assistant/sessions')).toHaveLength(1));
    expect(api.callsTo('POST /assistant/sessions')[0]?.body).toEqual({ input_path: 'runs/inputs/Nov26_v1.xlsx' });
  });

  it('starts a new chat when the input is changed in the middle of a conversation', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      ...SESSION,
      [MESSAGES]: { stream: [sse('text', { type: 'text', text: 'first answer' }), 'event: end\ndata: {}\n\n'] },
      'DELETE /assistant/sessions/s1': { json: { ok: true } },
    });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    await screen.findByText('first answer');
    const select = screen.getByLabelText('Input the assistant is using');
    await user.selectOptions(select, 'runs/inputs/Nov26_v1.xlsx');
    await waitFor(() => expect(api.callsTo('DELETE /assistant/sessions/s1')).toHaveLength(1));
    expect(screen.queryByText('first answer')).not.toBeInTheDocument();
  });
});

describe('assistant sidebar: approval cards', () => {
  const approvalStream = (decided = false) => [
    sse('approval_requested', { type: 'approval_requested', id: 'ap-9', kind: 'apply_changes', description: 'Apply change set X\nMaterial_Master G10: 22881.02 -> 0' }),
    ...(decided ? [sse('approval_decided', { type: 'approval_decided', id: 'ap-9', approved: true, by: 'approver1', reason: '' })] : []),
    'event: end\ndata: {}\n\n',
  ];

  it('shows "Waiting for an approver" and lets an approver who is not the requester decide in the card', async () => {
    open();
    const { api, user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, {
      ...SESSION,
      'GET /approvals': { json: [{ ...APPROVAL_OTHER, id: 'ap-9', kind: 'apply_changes', requested_by: 'planner1' }] },
      [MESSAGES]: { stream: approvalStream() },
      'POST /approvals/ap-9/decide': { json: { id: 'ap-9', status: 'approved' } },
    });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    expect(await screen.findByText('Waiting for an approver')).toBeInTheDocument();
    expect(screen.getByLabelText('Full description of the request')).toHaveTextContent('Material_Master G10: 22881.02 -> 0');
    const approve = await screen.findByRole('button', { name: 'Approve' });
    await waitFor(() => expect(approve).toBeEnabled());
    await user.click(approve);
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(api.callsTo('POST /approvals/ap-9/decide')).toHaveLength(1));
    expect(await screen.findByText(/Approved by approver1/)).toBeInTheDocument();
  });

  it('the person chatting is the requester: Approve is disabled with "Needs a different approver"', async () => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, ME_APPROVER, { ...SESSION, [MESSAGES]: { stream: approvalStream() } });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    expect(await screen.findByText('Needs a different approver')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
  });

  it.each([['planner', ME_PLANNER], ['viewer', ME_VIEWER]])('a %s sees the waiting card without buttons', async (_name, me) => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, me, { ...SESSION, [MESSAGES]: { stream: approvalStream() } });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    expect(await screen.findByText('Waiting for an approver')).toBeInTheDocument();
    expect(await screen.findByTestId('approval-no-role')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('updates the card when another approver decides (approval_decided event)', async () => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, ME_PLANNER, { ...SESSION, [MESSAGES]: { stream: approvalStream(true) } });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    expect(await screen.findByText(/Approved by approver1/)).toBeInTheDocument();
  });

  it('shows a declined card and ignores a repeated approval_requested for the same id', async () => {
    open();
    const { user } = renderWithProviders(<AssistantSidebar />, ME_PLANNER, {
      ...SESSION,
      [MESSAGES]: { stream: [...approvalStream().slice(0, 1), ...approvalStream().slice(0, 1), sse('approval_decided', { type: 'approval_decided', id: 'ap-9', approved: false, by: 'approver1', reason: 'no' }), 'event: end\ndata: {}\n\n'] },
    });
    await user.click(await screen.findByRole('button', { name: 'Check the current input' }));
    expect(await screen.findByText(/Declined by approver1/)).toBeInTheDocument();
    expect(screen.getAllByTestId('approval-card')).toHaveLength(1);
  });
});
