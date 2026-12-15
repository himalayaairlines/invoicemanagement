import { expect, test } from "@playwright/test";
import { signInAs, USERS } from "./helpers";

test.describe("Home page", () => {
  test("station staff see their step in the process and what needs their attention", async ({ browser }) => {
    const agent = await signInAs(browser, USERS.agent);
    const steps = agent.getByRole("list", { name: "How flights and services are verified" });
    await expect(steps.getByRole("listitem")).toHaveCount(3);
    await expect(steps.locator('[aria-current="step"]')).toHaveCount(1);
    await expect(steps.locator('[aria-current="step"]')).toContainText("Station staff (you)");
    await expect(agent.getByText(/returned for correction/).first()).toBeVisible();
    await expect(agent.getByText(/Setting up the system/)).toHaveCount(0);
  });

  test("the sector manager goes straight from Home to the day to verify", async ({ browser }) => {
    const manager = await signInAs(browser, USERS.manager);
    const task = manager.getByRole("listitem").filter({ hasText: "waiting for your verification" });
    await expect(task).toBeVisible();
    await task.getByRole("link", { name: "Verify now" }).click();
    await expect(manager.getByTestId("station-code")).toHaveText("KTM");
    await expect(manager.getByRole("button", { name: /^Not verified/ })).toContainText(/[1-9]/);
  });

  test("an administrator sees the setup checklist and the agreements ready to load", async ({ browser }) => {
    const admin = await signInAs(browser, USERS.admin);
    await expect(admin.getByText(/Setting up the system: \d of \d+ done/)).toBeVisible();
    await expect(admin.getByRole("progressbar", { name: "Setup progress" })).toBeVisible();
    await admin.goto("/admin/contracts");
    const agreements = admin.getByRole("table", { name: "Signed agreements ready to load" });
    await expect(agreements.getByRole("row").filter({ hasText: "QTR-CNT-2024-2130" })).toContainText("Loaded for DOH");
  });
});
