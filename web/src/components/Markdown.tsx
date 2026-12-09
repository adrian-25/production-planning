/*
 * Kind: component
 * Purpose: shows assistant text written in markdown-lite. Builds React elements from the parsed tree, so every string is
 *          escaped by React; there is no raw-HTML injection and no HTML parsing anywhere.
 * Used by: ChatMessage.
 */
import type { ReactNode } from 'react';
import { parseMarkdown, type Inline } from '../lib/markdown';
import { XTable } from '../ui';

function renderInline(items: Inline[]): ReactNode[] {
  return items.map((it, i) => {
    if (it.t === 'bold') return <strong key={i}>{it.v}</strong>;
    if (it.t === 'code') return <code key={i}>{it.v}</code>;
    return it.v;
  });
}

export function Markdown({ text }: { text: string }) {
  const blocks = parseMarkdown(text);
  return (
    <div className="markdown">
      {blocks.map((b, i) => {
        switch (b.t) {
          case 'h':
            return (
              <p key={i} className="markdown__heading">
                <strong>{renderInline(b.inline)}</strong>
              </p>
            );
          case 'ul':
            return (
              <ul key={i}>
                {b.items.map((item, j) => (
                  <li key={j}>{renderInline(item)}</li>
                ))}
              </ul>
            );
          case 'ol':
            return (
              <ol key={i}>
                {b.items.map((item, j) => (
                  <li key={j}>{renderInline(item)}</li>
                ))}
              </ol>
            );
          case 'pre':
            return (
              <pre key={i} className="markdown__pre">
                <code>{b.v}</code>
              </pre>
            );
          case 'table':
            return (
              <div key={i} className="markdown__table">
                <XTable
                  caption="Table in the assistant's answer"
                  hideCaption
                  dense
                  columns={b.head.map((cell, j) => ({ key: String(j), header: renderInline(cell), render: (row: Inline[][]) => renderInline(row[j] ?? []) }))}
                  rows={b.rows}
                  rowKey={(_row, j) => String(j)}
                />
              </div>
            );
          default:
            return <p key={i}>{renderInline(b.inline)}</p>;
        }
      })}
    </div>
  );
}
