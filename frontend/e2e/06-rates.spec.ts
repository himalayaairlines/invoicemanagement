import { expect, test } from "@playwright/test";
import { ktmDate, signInAs, USERS } from "./helpers";

test("contract team fixes a station's rates; the cost of flights is worked out from them", async ({ browser }) => {
  test.setTimeout(120_000);
  const code = "E2E_" + Math.random().toString(36).slice(2, 8).toUpperCase();
  const name = `Peak hour surcharge ${code}`;

  // 1. Contract team: tax and a new percentage rate on the Kathmandu ground handling contract.
  const team = await signInAs(browser, USERS.contracts, "/rates");
  await expect(team.getByRole("link", { name: "Administration" })).toHaveCount(0);
  await team.getByLabel("Station", { exact: true }).selectOption({ label: "KTM Kathmandu" });
  const contract = team.getByRole("region", { name: "Rates of SYN-KTM-GH-01" });
  await expect(contract.getByTestId("rate-HANDLING")).toContainText("185,000.00");
  await contract.getByRole("button", { name: "Set tax" }).click();
  await team.getByRole("dialog").getByLabel("Percent added on the flight total").fill("13");
  await team.getByRole("dialog").getByRole("button", { name: "Save tax" }).click();
  await expect(contract).toContainText("VAT 13% added on the total");

  await contract.getByRole("button", { name: "Add a rate" }).click();
  const dialog = team.getByRole("dialog");
  await dialog.getByLabel("Service", { exact: true }).selectOption("__new");
  await dialog.getByLabel("Service code").fill(code);
  await dialog.getByLabel("Service name").fill(name);
  await dialog.getByLabel("Unit", { exact: true }).fill("per flight");
  await dialog.getByLabel("Percentage of other charges").check();
  await dialog.getByLabel("Percent", { exact: true }).fill("25");
  await dialog.getByLabel("Ramp handling").check();
  await dialog.getByLabel("Effective from").fill("2020-01-01");
  await dialog.getByRole("button", { name: "Enter rate as draft" }).click();
  const row = contract.getByRole("row").filter({ hasText: name });
  await expect(row).toContainText("25% of Ramp handling");
  await expect(row.getByTestId(`rate-${code}`)).toContainText("No approved rate");

  // 2. The person who entered it cannot approve it; a second person can.
  await row.getByRole("button", { name: "Approve" }).click();
  await expect(team.getByText("different person").first()).toBeVisible();
  const second = await signInAs(browser, USERS.contracts2, "/rates");
  await second.getByLabel("Station", { exact: true }).selectOption({ label: "KTM Kathmandu" });
  const row2 = second.getByRole("region", { name: "Rates of SYN-KTM-GH-01" }).getByRole("row").filter({ hasText: name });
  await row2.getByRole("button", { name: "Approve" }).click();
  await expect(row2.getByTestId(`rate-${code}`)).toContainText("25% of Ramp handling");

  // 3. Costs as per contract: totals per currency for verified flights, with the breakdown per flight.
  const manager = await signInAs(browser, USERS.manager, "/rates/costs");
  await manager.getByLabel("From", { exact: true }).fill(ktmDate(-10));
  await manager.getByLabel("To", { exact: true }).fill(ktmDate());
  await expect(manager.getByTestId("total-NPR")).toBeVisible();
  const first = manager.getByRole("table", { name: "Flight costs" }).getByRole("row").nth(1);
  await first.getByRole("button").click();
  const breakdown = manager.getByRole("table", { name: /Cost as per SYN-KTM-GH-01/ }).first();
  await expect(breakdown).toContainText("VAT 13%");
  await expect(breakdown.getByTestId("cost-total")).toContainText("NPR");
  // Station staff do not see rates or costs.
  const agent = await signInAs(browser, USERS.agent);
  await expect(agent.getByRole("link", { name: "Rates and costs" })).toHaveCount(0);
});
