import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Markdown } from './Markdown';

describe('Markdown component', () => {
  it('renders paragraphs, bold, inline code, lists, headings and tables', () => {
    render(
      <Markdown
        text={'## Plan result\nThe fill rate is **95.9 %** for `nov_reference`.\n\n- first\n- second\n\n1. one\n2. two\n\n| Month | Lost |\n|---|---|\n| Nov | 10 |\n\n```\ncode block\n```'}
      />,
    );
    expect(screen.getByText('Plan result').tagName).toBe('STRONG');
    expect(screen.getByText('95.9 %').tagName).toBe('STRONG');
    expect(screen.getByText('nov_reference').tagName).toBe('CODE');
    expect(screen.getAllByRole('listitem')).toHaveLength(4);
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Month' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: '10' })).toBeInTheDocument();
    expect(screen.getByText('code block').tagName).toBe('CODE');
  });

  it('escapes HTML: script tags and event handlers stay visible text and never become elements', () => {
    const evil = '<script>window.hacked = true</script> <img src=x onerror="window.hacked = true"> <b>not bold</b>';
    const { container } = render(<Markdown text={evil} />);
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('b')).toBeNull();
    expect(container.textContent).toContain('<script>window.hacked = true</script>');
    expect(container.textContent).toContain('<img src=x onerror="window.hacked = true">');
    expect((window as unknown as { hacked?: boolean }).hacked).toBeUndefined();
  });

  it('escapes HTML inside bold, code, headings, lists, tables and fenced code', () => {
    const { container } = render(
      <Markdown text={'**<i>x</i>** `<u>y</u>`\n\n# <h1>big</h1>\n\n- <a href="javascript:alert(1)">link</a>\n\n| <s>h</s> |\n|---|\n| <em>c</em> |\n\n```\n<iframe src="x"></iframe>\n```'} />,
    );
    for (const tag of ['i', 'u', 'h1', 'a', 's', 'em', 'iframe']) expect(container.querySelector(tag)).toBeNull();
    expect(container.textContent).toContain('<a href="javascript:alert(1)">link</a>');
    expect(container.textContent).toContain('<iframe src="x"></iframe>');
  });

  it('does not turn markdown links or images into links or images', () => {
    const { container } = render(<Markdown text={'[click](javascript:alert(1)) ![pic](http://x/y.png) https://example.com'} />);
    expect(container.querySelector('a')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(container.textContent).toContain('[click](javascript:alert(1))');
  });

  it('renders nothing for empty text', () => {
    const { container } = render(<Markdown text="" />);
    expect(container.querySelector('p')).toBeNull();
  });
});
