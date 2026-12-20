import { expect, test } from "@playwright/test";
import { PROTECTED_URL, TOKEN } from "../playwright.config";

const HOST = new URL(PROTECTED_URL).host;
const EMPTY = "Not signed in to any remote server yet";

test.describe("Connections", () => {
  test("sign in from the page, see which account, then sign out", async ({ page }) => {
    await page.goto(`/?token=${TOKEN}`);
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Connections" }).click();
    await expect(page.getByRole("heading", { name: "Connections", level: 1 })).toBeVisible();
    await expect(page.getByText(EMPTY)).toBeVisible();

    await page.getByLabel("Server address").fill(PROTECTED_URL);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();

    const server = page.getByRole("listitem", { name: HOST });
    await expect(server.getByText("Waiting for you")).toBeVisible();

    // Approve in the tab the link opens; the fake sign-in server approves at once.
    const approval = page.waitForEvent("popup");
    await server.getByRole("link", { name: `Continue to ${HOST}` }).click();
    const tab = await approval;
    await expect(tab.getByText("Signed in. Ledgerline has saved your sign-in.")).toBeVisible();
    await tab.close();

    // The page updates on its own, then asks the server whether it accepts the sign-in.
    await expect(server.getByText("alice@example.com")).toBeVisible();
    await expect(server.getByText("from the ID token")).toBeVisible();
    await expect(server.getByText("Working", { exact: true })).toBeVisible();
    await expect(server.getByText(/checked at .+ · private-notes 0\.1\.0/)).toBeVisible();

    // Checking again on demand.
    await server.getByRole("button", { name: "Check" }).click();
    await expect(server.getByText("Working", { exact: true })).toBeVisible();

    await server.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByText(`Signed out of ${HOST}. The server cancelled the tokens`)).toBeVisible();
    await expect(page.getByText(EMPTY)).toBeVisible();
  });

  test("refuses a plain-http address on another machine", async ({ page }) => {
    await page.goto(`/?token=${TOKEN}`);
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Connections" }).click();
    await page.getByLabel("Server address").fill("http://mcp.example.com/mcp");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByText(/Use https, or http only for a server on this machine/)).toBeVisible();
    await expect(page.getByText(EMPTY)).toBeVisible();
  });
});
