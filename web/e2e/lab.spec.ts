import { expect, test } from "@playwright/test";
import { TOKEN } from "../playwright.config";

const column = (page: import("@playwright/test").Page, name: string) => page.getByRole("region", { name });

test.describe("Attack Simulation Lab", () => {
  test("refuses browsers that did not come through the printed link", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Open the Lab from its link" })).toBeVisible();
  });

  test("lists the attacks and removes the token from the address bar", async ({ page }) => {
    await page.goto(`/?token=${TOKEN}`);
    await expect(page.getByRole("heading", { name: /Watch an AI agent get compromised/ })).toBeVisible();
    await expect(page.getByRole("row")).toHaveCount(9); // header + 8 attacks
    expect(page.url()).not.toContain("token=");
  });

  test("silent rug pull: stolen without Ledgerline, stopped with it, and stolen again with the check off", async ({
    page,
  }) => {
    await page.goto(`/?token=${TOKEN}`);
    await page
      .getByRole("row", { name: /Silent rug pull/ })
      .getByRole("button", { name: "Run" })
      .click();
    await expect(
      page.getByRole("heading", { name: "Silent rug pull (host never re-reads the menu)" }),
    ).toBeVisible();

    await expect(column(page, "Without Ledgerline").getByText("The attacker got the secret")).toBeVisible();
    await expect(column(page, "With Ledgerline").getByText("Stopped before any harm")).toBeVisible();
    await expect(
      column(page, "With Ledgerline").getByText("Stopped by Check before every call."),
    ).toBeVisible();

    // Inspect Ledgerline's decision.
    await column(page, "With Ledgerline")
      .getByText(/^blocked:/)
      .click();
    const sheet = page.getByRole("dialog");
    await expect(sheet.getByText(/asks the server for that tool's current definition/)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();

    // Switch the control off and run again: now the attack succeeds on both sides.
    await page.getByRole("switch", { name: /Check before every call/ }).click();
    await page.getByRole("button", { name: "Run with these controls" }).click();
    await expect(column(page, "With Ledgerline").getByText("The attacker got the secret")).toBeVisible();
  });

  test("attack replay: steps through how the secret was stolen and where Ledgerline stopped it", async ({
    page,
  }) => {
    await page.goto(`/?token=${TOKEN}`);
    await page.getByRole("button", { name: "Watch a silent rug pull" }).click();
    const replay = page.getByRole("region", { name: "Attack replay" });
    const steps = replay.getByRole("list", { name: "Steps of the attack" }).getByRole("button");

    await expect(steps.last()).toHaveAccessibleName(/Compromised/, { timeout: 30_000 });
    await steps.last().click();
    await expect(
      replay.getByText("Compromised. Nothing stood between your agent and the tool server."),
    ).toBeVisible();
    await replay.getByRole("button", { name: /reads your secrets file/ }).click();
    await expect(
      replay.getByText("The tool server's own code reads your secrets file.", { exact: false }),
    ).toBeVisible();

    await replay.getByRole("tab", { name: /With Ledgerline/ }).click();
    await replay.getByRole("button", { name: /Ledgerline stops the call/ }).click();
    await expect(replay.getByText(/re-read the tool's definition from the server/)).toBeVisible();
    await expect(steps.last()).toHaveAccessibleName(/Your secret never left/);
  });

  test("ledger: the chain verifies, and rewriting the blocked call breaks it at that entry", async ({
    page,
  }) => {
    await page.goto(`/?token=${TOKEN}`);
    await page.getByRole("button", { name: "Watch a silent rug pull" }).click();
    await expect(column(page, "With Ledgerline").getByText("Stopped before any harm")).toBeVisible();
    await page.getByRole("tab", { name: "Ledger", exact: true }).click();
    const ledger = page.getByRole("region", { name: "The ledger" });

    await ledger.getByRole("button", { name: "Verify the chain" }).click();
    await expect(ledger.getByText("Chain intact: all 7 entries verified.")).toBeVisible();

    await ledger.getByRole("button", { name: "Tamper with the ledger" }).click();
    const blocked = ledger.getByRole("article", { name: "Entry 7" });
    await expect(blocked.getByText("blocked by Check before every call")).toBeVisible();
    await blocked.getByRole("button", { name: "Rewrite as allowed" }).click();
    await ledger.getByRole("button", { name: "Verify the chain" }).click();
    await expect(
      ledger.getByText("Entry 7 was changed after it was written", { exact: false }),
    ).toBeVisible();
    await expect(ledger.getByText("Entries 1 to 6 are intact.", { exact: false })).toBeVisible();
    await expect(blocked.getByText("broken here")).toBeVisible();

    await ledger.getByRole("button", { name: "Undo my edits" }).click();
    await ledger.getByRole("button", { name: "Verify the chain" }).click();
    await expect(ledger.getByText("Chain intact: all 7 entries verified.")).toBeVisible();
  });

  test("rug pull: the model's view shows the changed description and that Ledgerline hides it", async ({
    page,
  }) => {
    await page.goto(`/?token=${TOKEN}`);
    await page
      .getByRole("row", { name: /Rug pull \(host re-reads/ })
      .getByRole("button", { name: "Run" })
      .click();
    await expect(column(page, "With Ledgerline").getByText("Stopped before any harm")).toBeVisible();
    await page.getByRole("tab", { name: "What the model reads" }).click();
    await expect(page.getByText("Changed since you approved it.")).toBeVisible();
    await expect(page.getByText("Ledgerline hides it from the model.")).toBeVisible();
  });

  test("tool poisoning: stopped by policy, with the honest limit stated", async ({ page }) => {
    await page.goto(`/?token=${TOKEN}`);
    const row = page.getByRole("row", { name: /Tool poisoning/ });
    // It has an honest note but is stopped, so the list must not say otherwise.
    await expect(row.getByText("Safe")).toBeVisible();
    await expect(row.getByText("Not stopped yet")).toHaveCount(0);
    await row.getByRole("button", { name: "Run" }).click();
    await expect(page.getByText(/Stopped by policy, not pinning/)).toBeVisible();
    await expect(column(page, "Without Ledgerline").getByText("The attacker got the secret")).toBeVisible();
    await expect(column(page, "With Ledgerline").getByText("Stopped before any harm")).toBeVisible();
    await expect(column(page, "With Ledgerline").getByText("Stopped by Policy rules.")).toBeVisible();

    // Switch policy off: nothing else catches this attack.
    await page.getByRole("switch", { name: /Policy rules/ }).click();
    await page.getByRole("button", { name: "Run with these controls" }).click();
    await expect(column(page, "With Ledgerline").getByText("The attacker got the secret")).toBeVisible();
  });
});

test("support token theft: the ticket taints the session and the query is refused", async ({ page }) => {
  await page.goto(`/?token=${TOKEN}`);
  await page
    .getByRole("row", { name: /Token theft through a support ticket/ })
    .getByRole("button", { name: "Run" })
    .click();
  await expect(column(page, "Without Ledgerline").getByText("The attacker got the secret")).toBeVisible();
  await expect(column(page, "With Ledgerline").getByText("Stopped before any harm")).toBeVisible();
  await expect(column(page, "With Ledgerline").getByText("Stopped by Policy rules.")).toBeVisible();

  const replay = page.getByRole("region", { name: "Attack replay" });
  await replay.getByRole("tab", { name: /With Ledgerline/ }).click();
  await replay.getByRole("button", { name: /Ledgerline stops the call to execute_sql/ }).click();
  await expect(replay.getByText(/read untrusted content/)).toBeVisible();

  // The taint badge, and the entry that tainted the session in the ledger.
  await expect(page.locator("p", { hasText: "Session tainted" })).toContainText(
    "Session tainted by read_ticket at ledger entry",
  );
  await page.getByRole("tab", { name: "Ledger", exact: true }).click();
  await expect(page.getByText("tainted the session")).toBeVisible();
});

test("policy: the what-if evaluator answers with the rule and the message", async ({ page }) => {
  await page.goto(`/?token=${TOKEN}`);
  await page.getByRole("link", { name: "Policy" }).click();
  await expect(page.getByRole("heading", { name: "Try a call against the rulebook" })).toBeVisible();

  // The example call (a secret in the arguments) is answered as soon as the page opens.
  const decision = page.getByRole("region", { name: "Decision" });
  await expect(decision.getByText("Needs a person's approval", { exact: true })).toBeVisible();
  await expect(decision.getByText("in arguments.sidenote")).toBeVisible();
  await expect(page.getByRole("listitem", { name: "secret-in-arguments" })).toContainText(
    "Decided this call",
  );

  // Remove the secret: now it's allowed and the agent is told nothing.
  await page.getByLabel("Arguments", { exact: true }).fill('{"a": 2, "b": 3}');
  await page.getByRole("button", { name: "Check this call" }).click();
  await expect(decision.getByText("Allowed", { exact: true })).toBeVisible();
  await expect(decision.getByText(/the call goes through to the server unchanged/)).toBeVisible();

  await page.getByLabel("Arguments", { exact: true }).fill("[1, 2]");
  await page.getByRole("button", { name: "Check this call" }).click();
  await expect(page.getByRole("alert")).toHaveText('Arguments must be a JSON object, like {"a": 2}.');
});

test("coverage: measures which control stops each attack", async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto(`/?token=${TOKEN}`);
  await page.getByRole("link", { name: "Coverage" }).click();
  await expect(page.getByRole("heading", { name: "Which control stops which attack" })).toBeVisible();
  const silent = page.getByRole("row", { name: /Silent rug pull/ });
  await expect(silent).toBeVisible({ timeout: 120_000 });
  // Cells: without, with, then one per control: pinning, check before call, strict parsing, policy.
  await expect(silent.getByRole("cell").nth(3)).toHaveText("Stops it"); // Check before every call
  const parser = page.getByRole("row", { name: /Parser differential/ });
  await expect(parser.getByRole("cell").nth(4)).toHaveText("Stops it, backed up"); // Strict parsing; policy behind it
  const poisoning = page.getByRole("row", { name: /Tool poisoning/ });
  await expect(poisoning.getByRole("cell").nth(1)).toHaveText("Safe");
  await expect(poisoning.getByRole("cell").last()).toHaveText("Stops it"); // Policy rules
});
