// Splits a rulebook's Cedar text into one block per rule, so the rules that decided a call can be lit up.
// Pure: easy to test.

export interface RuleBlock {
  /** The rule's @id, or null for text before the first rule (the file's opening comments). */
  id: string | null;
  text: string;
}

const RULE_ID = /^@id\("([^"]*)"\)/;

/** Comment lines directly above a rule belong to that rule; everything else stays where it is. */
export function ruleBlocks(rules: string): RuleBlock[] {
  const blocks: RuleBlock[] = [{ id: null, text: "" }];
  let pending: string[] = [];
  const append = (lines: string[]) => {
    const last = blocks.at(-1);
    if (last && lines.length) last.text += (last.text ? "\n" : "") + lines.join("\n");
  };

  for (const line of rules.split("\n")) {
    const id = RULE_ID.exec(line.trim())?.[1];
    if (id !== undefined) {
      // Comments right above the rule move with it; a blank line breaks that link.
      const lastBlank = pending.map((l) => l.trim() === "").lastIndexOf(true);
      append(pending.slice(0, lastBlank + 1));
      blocks.push({ id, text: [...pending.slice(lastBlank + 1), line].join("\n") });
      pending = [];
    } else if (line.trim() === "" || line.trim().startsWith("//")) {
      pending.push(line);
    } else {
      append([...pending, line]);
      pending = [];
    }
  }
  append(pending);
  return blocks.map((b) => ({ ...b, text: b.text.replace(/^\n+|\n+$/g, "") })).filter((b) => b.text !== "");
}
