import { describe, expect, it } from "vitest";
import { ruleBlocks } from "./rulebook";

const RULES = `// Starter rulebook.
// Every rule needs a stable @id.

@id("allow-tool-calls")
permit (principal, action == Action::"call_tool", resource);

// Money needs a person.
@id("refunds-need-a-person")
forbid (principal, action == Action::"call_tool", resource == Tool::"issue_refund")
unless { context.approved_by_human };
`;

describe("ruleBlocks", () => {
  it("gives one block per rule, with the comments right above it", () => {
    expect(ruleBlocks(RULES)).toEqual([
      { id: null, text: "// Starter rulebook.\n// Every rule needs a stable @id." },
      {
        id: "allow-tool-calls",
        text: '@id("allow-tool-calls")\npermit (principal, action == Action::"call_tool", resource);',
      },
      {
        id: "refunds-need-a-person",
        text: '// Money needs a person.\n@id("refunds-need-a-person")\nforbid (principal, action == Action::"call_tool", resource == Tool::"issue_refund")\nunless { context.approved_by_human };',
      },
    ]);
  });

  it("keeps every line, in order", () => {
    const joined = ruleBlocks(RULES)
      .map((b) => b.text)
      .join("\n");
    const meaningful = (t: string) => t.split("\n").filter((l) => l.trim() !== "");
    expect(meaningful(joined)).toEqual(meaningful(RULES));
  });
});
