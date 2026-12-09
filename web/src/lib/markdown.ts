/*
 * Kind: library (parser)
 * Purpose: "markdown-lite" for assistant replies: paragraphs, headings, **bold**, `inline code`, bullet and numbered lists,
 *          pipe tables and fenced code. It produces a plain data tree; components/Markdown.tsx turns the tree into React
 *          elements. No HTML is ever produced here, so nothing in the text can become markup or script. Links, images and
 *          raw HTML are deliberately not supported: they stay as visible text.
 * Used by: components/Markdown.
 */

export type Inline = { t: 'text'; v: string } | { t: 'bold'; v: string } | { t: 'code'; v: string };

export type Block =
  | { t: 'p'; inline: Inline[] }
  | { t: 'h'; level: number; inline: Inline[] }
  | { t: 'ul'; items: Inline[][] }
  | { t: 'ol'; items: Inline[][] }
  | { t: 'table'; head: Inline[][]; rows: Inline[][][] }
  | { t: 'pre'; v: string };

const INLINE_TOKEN = /(`[^`\n]+`|\*\*[^*\n]+\*\*)/;

export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  for (const part of text.split(INLINE_TOKEN)) {
    if (part === '') continue;
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) out.push({ t: 'code', v: part.slice(1, -1) });
    else if (part.startsWith('**') && part.endsWith('**') && part.length > 4) out.push({ t: 'bold', v: part.slice(2, -2) });
    else out.push({ t: 'text', v: part });
  }
  return out;
}

const BULLET = /^\s*[-*+]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const HEADING = /^(#{1,6})\s+(.*)$/;
const FENCE = /^\s*```/;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

function splitRow(line: string): string[] {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
}

function isBlockStart(line: string, next: string | undefined): boolean {
  return FENCE.test(line) || HEADING.test(line) || BULLET.test(line) || NUMBERED.test(line) || (TABLE_ROW.test(line) && next !== undefined && TABLE_RULE.test(next));
}

export function parseMarkdown(source: string): Block[] {
  const lines = source.replace(/\r\n?/g, '\n').split('\n');
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? '';
    const next = lines[i + 1];
    if (line.trim() === '') {
      i += 1;
    } else if (FENCE.test(line)) {
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !FENCE.test(lines[i] ?? '')) {
        body.push(lines[i] ?? '');
        i += 1;
      }
      i += 1; // closing fence (or end of text)
      blocks.push({ t: 'pre', v: body.join('\n') });
    } else if (HEADING.test(line)) {
      const m = HEADING.exec(line);
      blocks.push({ t: 'h', level: (m?.[1] ?? '#').length, inline: parseInline(m?.[2] ?? '') });
      i += 1;
    } else if (TABLE_ROW.test(line) && next !== undefined && TABLE_RULE.test(next)) {
      const head = splitRow(line).map(parseInline);
      const rows: Inline[][][] = [];
      i += 2;
      while (i < lines.length && TABLE_ROW.test(lines[i] ?? '')) {
        rows.push(splitRow(lines[i] ?? '').map(parseInline));
        i += 1;
      }
      blocks.push({ t: 'table', head, rows });
    } else if (BULLET.test(line) || NUMBERED.test(line)) {
      const ordered = NUMBERED.test(line) && !BULLET.test(line);
      const items: Inline[][] = [];
      while (i < lines.length) {
        const m = (ordered ? NUMBERED : BULLET).exec(lines[i] ?? '');
        if (!m) break;
        items.push(parseInline(m[1] ?? ''));
        i += 1;
      }
      blocks.push({ t: ordered ? 'ol' : 'ul', items });
    } else {
      const para: string[] = [];
      while (i < lines.length && (lines[i] ?? '').trim() !== '' && !(para.length > 0 && isBlockStart(lines[i] ?? '', lines[i + 1]))) {
        para.push((lines[i] ?? '').trim());
        i += 1;
      }
      blocks.push({ t: 'p', inline: parseInline(para.join(' ')) });
    }
  }
  return blocks;
}
