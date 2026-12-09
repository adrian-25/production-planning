import { describe, expect, it } from 'vitest';
import { parseInline, parseMarkdown } from './markdown';

describe('markdown-lite parser', () => {
  it('parses paragraphs and joins wrapped lines', () => {
    expect(parseMarkdown('one\ntwo\n\nthree')).toEqual([
      { t: 'p', inline: [{ t: 'text', v: 'one two' }] },
      { t: 'p', inline: [{ t: 'text', v: 'three' }] },
    ]);
  });
  it('parses bold and code inline, leaving unmatched markers as text', () => {
    expect(parseInline('a **b** `c` **d')).toEqual([
      { t: 'text', v: 'a ' }, { t: 'bold', v: 'b' }, { t: 'text', v: ' ' }, { t: 'code', v: 'c' }, { t: 'text', v: ' **d' },
    ]);
    expect(parseInline('')).toEqual([]);
  });
  it('parses headings, bullet and numbered lists', () => {
    const blocks = parseMarkdown('## Title\n- a\n* b\n\n1. x\n2) y');
    expect(blocks[0]).toMatchObject({ t: 'h', level: 2 });
    expect(blocks[1]).toMatchObject({ t: 'ul' });
    expect((blocks[1] as { items: unknown[] }).items).toHaveLength(2);
    expect(blocks[2]).toMatchObject({ t: 'ol' });
  });
  it('parses a table and stops it at the first non-row line', () => {
    const blocks = parseMarkdown('| A | B |\n|---|:--:|\n| 1 | 2 |\n| 3 | 4 |\nafter');
    expect(blocks[0]).toMatchObject({ t: 'table' });
    expect((blocks[0] as { rows: unknown[] }).rows).toHaveLength(2);
    expect(blocks[1]).toMatchObject({ t: 'p' });
  });
  it('treats a pipe line without a rule line as a paragraph', () => {
    expect(parseMarkdown('| a | b |')[0]).toMatchObject({ t: 'p' });
  });
  it('parses fenced code, including an unclosed fence', () => {
    expect(parseMarkdown('```\nx <b>\ny\n```\ntext')).toEqual([{ t: 'pre', v: 'x <b>\ny' }, { t: 'p', inline: [{ t: 'text', v: 'text' }] }]);
    expect(parseMarkdown('```\nopen')[0]).toEqual({ t: 'pre', v: 'open' });
  });
  it('ends a paragraph where a list starts', () => {
    const blocks = parseMarkdown('intro\n- a');
    expect(blocks.map((b) => b.t)).toEqual(['p', 'ul']);
  });
  it('handles CRLF and empty input', () => {
    expect(parseMarkdown('a\r\n\r\nb')).toHaveLength(2);
    expect(parseMarkdown('')).toEqual([]);
  });
});
