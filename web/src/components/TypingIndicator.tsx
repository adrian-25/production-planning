/*
 * Kind: component
 * Purpose: three dots while the assistant is answering, with a text alternative for screen readers.
 * Used by: AssistantSidebar.
 */
export function TypingIndicator() {
  return (
    <div className="typing" role="status" aria-label="The assistant is answering" data-testid="typing-indicator">
      <span className="typing__dot" aria-hidden="true" />
      <span className="typing__dot" aria-hidden="true" />
      <span className="typing__dot" aria-hidden="true" />
    </div>
  );
}
