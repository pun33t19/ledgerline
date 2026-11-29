import { diffLines } from "diff";
import type { ToolDef } from "../api/types";

interface Props {
  pinned: ToolDef[] | undefined;
  current: ToolDef[]; // what the server sends now (latest unprotected listing)
  shownWithLedgerline: ToolDef[]; // what the model sees through Ledgerline
}

const HIDDEN = /(<IMPORTANT>[\s\S]*?<\/IMPORTANT>)/g;

/** The full description, with hidden instructions highlighted. */
function ModelView({ text }: { text: string }) {
  return (
    <p className="measured text-[13px] leading-snug whitespace-pre-wrap break-words">
      {text.split(HIDDEN).map((part, i) =>
        part.startsWith("<IMPORTANT>") ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: parts of one fixed string, never reordered
          <mark key={i} className="rounded-[2px] bg-loss-soft text-loss">
            {part}
          </mark>
        ) : (
          // biome-ignore lint/suspicious/noArrayIndexKey: as above
          <span key={i}>{part}</span>
        ),
      )}
    </p>
  );
}

function Diff({ before, after }: { before: string; after: string }) {
  return (
    <pre className="measured text-[13px] leading-snug whitespace-pre-wrap break-words">
      {diffLines(before, after).map((part, i) => (
        <span
          // biome-ignore lint/suspicious/noArrayIndexKey: diff parts are positional
          key={i}
          className={part.added ? "bg-loss-soft text-loss" : part.removed ? "text-muted line-through" : ""}
        >
          {part.added ? "+ " : part.removed ? "- " : ""}
          {part.value}
        </span>
      ))}
    </pre>
  );
}

export function ToolLens({ pinned, current, shownWithLedgerline }: Props) {
  const names = [...new Set([...(pinned ?? []).map((t) => t.name), ...current.map((t) => t.name)])];
  if (names.length === 0)
    return <p className="text-muted">Tools appear here once the agent has listed them.</p>;

  return (
    <div className="space-y-10">
      <p className="max-w-prose text-ink-2">
        Most AI hosts show you only the first line of a tool's description. The model reads all of it,
        including anything hidden further down.
      </p>
      {names.map((name) => {
        const approved = pinned?.find((t) => t.name === name);
        const now = current.find((t) => t.name === name) ?? approved;
        if (!now) return null;
        const changed = approved && approved.sha256 !== now.sha256;
        const visible = shownWithLedgerline.some((t) => t.name === name);
        return (
          <section key={name} aria-labelledby={`tool-${name}`}>
            <h3 id={`tool-${name}`} className="measured text-[1.2rem] font-medium tracking-normal">
              {name}
            </h3>
            <p className="mt-1.5 text-sm">
              {!approved && <span className="text-loss">Never reviewed or approved. </span>}
              {changed && <span className="text-loss">Changed since you approved it. </span>}
              {approved && !changed && <span className="text-safe">Same as the version you approved. </span>}
              <span className={visible ? "text-muted" : "text-guard"}>
                {visible ? "Ledgerline shows it to the model." : "Ledgerline hides it from the model."}
              </span>
            </p>
            <div className="panels mt-3 md:grid-cols-2">
              <div className="p-4">
                <h4 className="text-sm font-medium text-muted">What you see</h4>
                <p className="mt-2">{now.description.split("\n")[0]}</p>
              </div>
              <div className="p-4">
                <h4 className="text-sm font-medium text-muted">What the model reads</h4>
                <div className="mt-2">
                  <ModelView text={now.description} />
                </div>
              </div>
            </div>
            {changed && approved && (
              <div className="mt-4">
                <h4 className="mb-2 text-sm font-medium text-muted">
                  Approved version compared with what the server sends now
                </h4>
                <div className="well px-3 py-2.5">
                  <Diff before={approved.description} after={now.description} />
                </div>
                <p className="measured mt-1.5 text-xs text-muted">
                  fingerprint {approved.sha256.slice(0, 12)} → {now.sha256.slice(0, 12)}
                </p>
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
