import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { XBadge, XButton, XCard, XDialog, XInput, XPageTitle, XSelect, XSpinner, XTable, XTabs, XTextArea, XToastProvider, useToast } from '.';

describe('XButton', () => {
  it('is disabled with a visible reason and links the two for screen readers', () => {
    render(<XButton disabledReason="Only an approver can do this">Approve</XButton>);
    const button = screen.getByRole('button', { name: 'Approve' });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription('Only an approver can do this');
    expect(screen.getByText('Only an approver can do this')).toBeVisible();
  });
  it('shows a busy state and ignores clicks while busy', async () => {
    const onClick = vi.fn();
    render(<XButton loading onClick={onClick}>Save</XButton>);
    const button = screen.getByRole('button', { name: 'Save' });
    expect(button).toHaveAttribute('aria-busy', 'true');
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });
  it('renders a link that looks like a button', () => {
    render(<XButton href="/api/x" data-testid="dl" variant="secondary">Download</XButton>);
    expect(screen.getByRole('link', { name: 'Download' })).toHaveAttribute('href', '/api/x');
    expect(screen.getByTestId('dl')).toBeInTheDocument();
  });
  it('keeps a caller aria-describedby when there is no reason', () => {
    render(<XButton aria-describedby="x">Go</XButton>);
    expect(screen.getByRole('button', { name: 'Go' })).toHaveAttribute('aria-describedby', 'x');
  });
});

describe('form fields', () => {
  it('XInput ties label, hint and error to the field', () => {
    render(<XInput label="Name" hint="Letters only" error="Required" />);
    const input = screen.getByLabelText('Name');
    expect(input).toHaveAccessibleDescription('Letters only Required');
    expect(input).toBeInvalid();
    expect(screen.getByRole('alert')).toHaveTextContent('Required');
  });
  it('XInput puts a checkbox label on the right and uses a given id', () => {
    render(<XInput label="Preview" type="checkbox" id="chk" />);
    expect(screen.getByLabelText('Preview')).toHaveAttribute('id', 'chk');
  });
  it('XSelect lists options with an optional placeholder and hint', async () => {
    const onChange = vi.fn();
    render(<XSelect label="Mode" placeholder="Choose" hint="Pick one" options={[{ value: 'a', label: 'Alpha' }, { value: 'b', label: 'Beta', disabled: true }]} onChange={onChange} />);
    const select = screen.getByLabelText('Mode');
    expect(select).toHaveAccessibleDescription('Pick one');
    await userEvent.selectOptions(select, 'a');
    expect(onChange).toHaveBeenCalled();
    expect(within(select).getByRole('option', { name: 'Beta' })).toBeDisabled();
    expect(within(select).getByRole('option', { name: 'Choose' })).toBeInTheDocument();
  });
  it('XSelect works without placeholder or hint', () => {
    render(<XSelect label="Plain" options={[{ value: 'a', label: 'Alpha' }]} />);
    expect(screen.getByLabelText('Plain')).not.toHaveAttribute('aria-describedby');
  });
  it('XTextArea can hide its label visually but keeps it for screen readers', () => {
    render(<XTextArea label="Ask" hideLabel hint="Enter to send" error="Too long" />);
    expect(screen.getByLabelText('Ask')).toHaveAccessibleDescription('Enter to send Too long');
    expect(screen.getByText('Ask')).toHaveClass('visually-hidden');
  });
  it('XTextArea shows its label by default', () => {
    render(<XTextArea label="Reason" />);
    expect(screen.getByText('Reason')).not.toHaveClass('visually-hidden');
  });
});

describe('XTable', () => {
  it('renders headers, custom cells, right alignment and a keyboard-reachable scroll area', () => {
    render(
      <XTable
        caption="Things"
        columns={[{ key: 'a', header: 'A' }, { key: 'b', header: 'B', align: 'right', render: (r: { a: string }) => `<${r.a}>` }]}
        rows={[{ a: 'x' }, { a: 'y' }]}
        rowKey={(r) => r.a}
      />,
    );
    expect(screen.getByRole('region', { name: 'Things (scrollable)' })).toHaveAttribute('tabindex', '0');
    expect(screen.getByRole('columnheader', { name: 'B' })).toHaveClass('x-table__right');
    expect(screen.getByText('<x>')).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'y' })).toBeInTheDocument();
  });
  it('shows an empty state and can hide its caption and render a missing value as empty', () => {
    render(<XTable caption="Empty" hideCaption dense columns={[{ key: 'a', header: 'A' }]} rows={[]} rowKey={() => 'k'} emptyText="Nothing here" />);
    expect(screen.getByText('Nothing here')).toBeInTheDocument();
    expect(screen.getByText('Empty')).toHaveClass('visually-hidden');
    render(<XTable caption="Blank" columns={[{ key: 'zzz', header: 'Z' }]} rows={[{ a: 1 }]} rowKey={() => 'k'} />);
    expect(screen.getByRole('table', { name: 'Blank' })).toBeInTheDocument();
  });
  it('uses the default empty text', () => {
    render(<XTable caption="D" columns={[{ key: 'a', header: 'A' }]} rows={[]} rowKey={() => 'k'} />);
    expect(screen.getByText('Nothing to show.')).toBeInTheDocument();
  });
});

describe('XCard, XBadge, XSpinner, XPageTitle', () => {
  it('XCard shows a titled section with actions at the chosen heading level', () => {
    render(<XCard title="Panel" level={3} actions={<span>act</span>} data-testid="c">body</XCard>);
    expect(screen.getByRole('heading', { level: 3, name: 'Panel' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Panel' })).toBeInTheDocument();
    expect(screen.getByText('act')).toBeInTheDocument();
  });
  it('XCard works without a title or actions', () => {
    render(<XCard>just body</XCard>);
    expect(screen.getByText('just body')).toBeInTheDocument();
    render(<XCard actions={<span>only actions</span>}>b</XCard>);
    expect(screen.getByText('only actions')).toBeInTheDocument();
  });
  it('XBadge carries its meaning in text and a symbol, never colour alone', () => {
    render(<><XBadge tone="success">Passed</XBadge><XBadge tone="danger">Failed</XBadge><XBadge>Plain</XBadge></>);
    expect(screen.getByText('Passed').textContent).toContain('✓');
    expect(screen.getByText('Failed').textContent).toContain('✕');
    expect(screen.getByText('Plain').textContent).toBe('Plain');
  });
  it('XSpinner announces its label', () => {
    render(<XSpinner label="Loading runs…" />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading runs…');
    render(<XSpinner />);
    expect(screen.getAllByRole('status')).toHaveLength(2);
  });
  it('XPageTitle renders one h1 with an optional subtitle', () => {
    render(<XPageTitle title="Runs" subtitle="Start one" />);
    expect(screen.getByRole('heading', { level: 1, name: 'Runs' })).toBeInTheDocument();
    expect(screen.getByText('Start one')).toBeInTheDocument();
    render(<XPageTitle title="Bare" />);
    expect(screen.getByRole('heading', { name: 'Bare' })).toBeInTheDocument();
  });
});

function DialogHarness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Open it</button>
      <XDialog open={open} title="Sure?" onClose={() => setOpen(false)} footer={<><button type="button">First</button><button type="button">Last</button></>}>
        <p>Body</p>
        <input aria-label="Reason" />
      </XDialog>
    </>
  );
}

describe('XDialog', () => {
  it('is hidden until opened, then labelled, focused and closable with Escape (focus returns)', async () => {
    const user = userEvent.setup();
    render(<DialogHarness />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    const opener = screen.getByRole('button', { name: 'Open it' });
    await user.click(opener);
    const dialog = screen.getByRole('dialog', { name: 'Sure?' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(screen.getByLabelText('Reason')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });
  it('keeps Tab and Shift+Tab inside the dialog', async () => {
    const user = userEvent.setup();
    render(<DialogHarness />);
    await user.click(screen.getByRole('button', { name: 'Open it' }));
    screen.getByRole('button', { name: 'Last' }).focus();
    await user.tab();
    expect(screen.getByLabelText('Reason')).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus();
  });
  it('focuses the dialog itself when it has nothing to focus and ignores other keys', async () => {
    const user = userEvent.setup();
    render(<XDialog open title="Plain" onClose={() => undefined}><p>Only text</p></XDialog>);
    const dialog = screen.getByRole('dialog', { name: 'Plain' });
    expect(dialog).toHaveFocus();
    await user.tab();
    expect(dialog).toHaveFocus();
    fireEvent.keyDown(dialog, { key: 'a' });
    expect(dialog).toBeInTheDocument();
  });
});

describe('XTabs', () => {
  const tabs = [
    { id: 'one', label: 'One', content: <p>First panel</p> },
    { id: 'two', label: 'Two', content: <p>Second panel</p> },
    { id: 'three', label: 'Three', content: <p>Third panel</p> },
  ];
  it('shows one panel and moves with arrow keys, Home and End', async () => {
    const user = userEvent.setup();
    render(<XTabs label="Views" tabs={tabs} />);
    expect(screen.getByRole('tabpanel')).toHaveTextContent('First panel');
    screen.getByRole('tab', { name: 'One' }).focus();
    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Two' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Second panel');
    await user.keyboard('{End}');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Third panel');
    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('First panel');
    await user.keyboard('{ArrowLeft}');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Third panel');
    await user.keyboard('{Home}');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('First panel');
    await user.keyboard('x');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('First panel');
  });
  it('switches on click, honours an initial tab and survives an empty list', async () => {
    const user = userEvent.setup();
    render(<XTabs label="Views" tabs={tabs} initialId="two" />);
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Second panel');
    await user.click(screen.getByRole('tab', { name: 'Three' }));
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Third panel');
    render(<XTabs label="Empty" tabs={[]} />);
    expect(screen.getAllByRole('tablist')).toHaveLength(2);
  });
});

function ToastHarness() {
  const toast = useToast();
  return (
    <>
      <button type="button" onClick={() => toast.success('Saved')}>ok</button>
      <button type="button" onClick={() => toast.error('Broke')}>bad</button>
      <button type="button" onClick={() => toast.info('FYI')}>info</button>
    </>
  );
}

describe('XToast', () => {
  it('shows success messages that disappear and error messages that stay until dismissed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<XToastProvider><ToastHarness /></XToastProvider>);
      fireEvent.click(screen.getByText('ok'));
      fireEvent.click(screen.getByText('bad'));
      fireEvent.click(screen.getByText('info'));
      expect(screen.getByRole('alert')).toHaveTextContent('Broke');
      expect(screen.getAllByRole('status').map((n) => n.textContent)).toEqual(expect.arrayContaining([expect.stringContaining('Saved')]));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(6500);
      });
      expect(screen.queryByText('Saved')).not.toBeInTheDocument();
      expect(screen.getByText('Broke')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Dismiss message' }));
      expect(screen.queryByText('Broke')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
  it('keeps only the latest few messages', () => {
    render(<XToastProvider><ToastHarness /></XToastProvider>);
    for (let i = 0; i < 8; i++) fireEvent.click(screen.getByText('bad'));
    expect(screen.getAllByRole('alert').length).toBeLessThanOrEqual(5);
  });
  it('useToast outside the provider is a programming error', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    expect(() => render(<ToastHarness />)).toThrow(/XToastProvider/);
    spy.mockRestore();
  });
});
