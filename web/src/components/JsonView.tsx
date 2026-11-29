// Pretty-printed JSON with light colouring. Rendered as text nodes only (never as HTML).
// Keys in the instrument's colour; values in ink. Status colours stay reserved for status.
interface Props {
  value: unknown;
}

const TOKEN = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;

export function JsonView({ value }: Props) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  const parts: React.ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(TOKEN)) {
    const index = match.index ?? 0;
    if (index > last) parts.push(text.slice(last, index));
    const [whole, str, colon, literal] = match;
    const className = str && colon ? "text-guard" : str ? "text-ink" : literal ? "text-ink-2" : "text-ink-2";
    parts.push(
      <span key={index} className={className}>
        {whole}
      </span>,
    );
    last = index + whole.length;
  }
  parts.push(text.slice(last));
  return (
    <pre className="well measured overflow-x-auto p-3 text-[13px] leading-snug whitespace-pre-wrap break-words text-muted">
      {parts}
    </pre>
  );
}
