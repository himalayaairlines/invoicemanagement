import { expect, test } from "@playwright/test";
import { signInAs, USERS } from "./helpers";

test("administration: rate status and dates, search, audit history, failed jobs", async ({ browser }) => {
  const page = await signInAs(browser, USERS.admin, "/admin/rates");
  const rates = page.getByRole("table", { name: "Rate versions" });
  await expect(rates.getByRole("columnheader", { name: "Effective from" })).toBeVisible();
  await expect(rates.getByRole("columnheader", { name: "Approval status" })).toBeVisible();

  await page.getByLabel("Approval status").selectOption("DRAFT");
  await page.getByLabel("Search rate versions").fill("SYN-KTM");
  const draft = rates.getByRole("row").filter({ hasText: "Draft, awaiting approval" });
  await expect(draft).toHaveCount(1);
  await expect(draft).toContainText("192,500");
  // Four-eyes: the administrator who entered a rate cannot approve it.
  await expect(draft).toContainText("Needs another administrator");
  await expect(draft.getByRole("button", { name: "Approve" })).toHaveCount(0);

  await page.getByLabel("Approval status").selectOption("");
  await page.getByLabel("Search rate versions").fill("DXB");
  await expect(rates.getByRole("row").filter({ hasText: "KTM" })).toHaveCount(0);
  await expect(rates.getByRole("row").filter({ hasText: "DXB" }).first()).toBeVisible();
  await page.getByLabel("Search rate versions").fill("zzzz-no-such");
  await expect(page.getByText("No rate versions match")).toBeVisible();

  // The Doha QAS agreement: its four amounts that are unclear in the scan wait as flagged drafts.
  await page.getByLabel("Search rate versions").fill("QTR-CNT-2024-2130");
  await page.getByLabel("Approval status").selectOption("DRAFT");
  await expect(rates.getByRole("row").filter({ hasText: "UNCLEAR IN SCAN" })).toHaveCount(4);
  await page.getByLabel("Approval status").selectOption("APPROVED");
  const turn = rates.getByRole("row").filter({ hasText: "Turnaround handling A319/A320" });
  await expect(turn).toHaveCount(2);
  await expect(turn.filter({ hasText: "2024-04-01" })).toContainText("12,556");
  await expect(turn.filter({ hasText: "2024-08-01" })).toContainText("13,184");
  await expect(rates.getByRole("row").filter({ hasText: "Ground power unit 28V" })).toContainText("Minimum 1");
  await expect(rates.getByRole("row").filter({ hasText: "Crew transportation" })).toContainText("On quotation");
  await page.getByLabel("Search rate versions").fill("");
  await page.getByLabel("Approval status").selectOption("");

  const sections = page.getByRole("navigation", { name: "Administration sections" });
  await sections.getByRole("link", { name: "Contracts" }).click();
  const qas = page.getByRole("table", { name: "Contracts" }).getByRole("row").filter({ hasText: "QTR-CNT-2024-2130" });
  await expect(qas).toContainText("2.5%");
  await expect(qas).toContainText("2027-03-31");
  await sections.getByRole("link", { name: "Service catalogue" }).click();
  await page.getByLabel("Search service catalogue").fill("3.4.1");
  await expect(page.getByRole("table", { name: "Service catalogue" }).getByRole("row")).toHaveCount(7);   // header + 6 rows of section 3.4.1

  for (const [link, table] of [["Stations", "Stations"], ["Vendors", "Vendors"], ["Contracts", "Contracts"], ["Users", "Users"]]) {
    await page.getByRole("navigation", { name: "Administration sections" }).getByRole("link", { name: link }).click();
    await expect(page.getByRole("table", { name: table }).getByRole("row").nth(1)).toBeVisible();
  }
  await expect(page.getByRole("row").filter({ hasText: "Sita Tamang" })).toContainText("sector manager");

  await page.getByRole("link", { name: "Audit history" }).click();
  await page.getByLabel("Search user, action, record or detail").fill("auth.demo_login");
  await expect(page.getByRole("table", { name: "Audit history" }).getByRole("row").nth(1)).toContainText("auth.demo_login");

  await page.getByRole("link", { name: "Background jobs" }).click();
  await expect(page.getByText("No failed jobs").or(page.getByRole("table", { name: "Background jobs" }))).toBeVisible();
});
