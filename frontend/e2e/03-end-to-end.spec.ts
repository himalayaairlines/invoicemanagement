import { expect, test } from "@playwright/test";
import { addServices, openSheet, signInAs, uniqueFlight, USERS } from "./helpers";

test("station entry, return for correction, correction with a reason, and verification by name", async ({ browser }) => {
  test.setTimeout(120_000);
  const flight = uniqueFlight();

  // 1. Station staff log a departure.
  const agent = await signInAs(browser, USERS.agent, "/station/flight-log");
  const nav = agent.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "Invoice verification" })).toHaveCount(0);
  await agent.getByRole("button", { name: "Add flight", exact: true }).first().click();
  const cell = (col: string) => agent.locator(`[data-col="${col}"]`).last();
  await cell("flight_number").fill(flight);
  await cell("route_from").fill("KTM");
  await cell("route_to").fill("CAN");
  await cell("aircraft_reg").selectOption("9N-ALW");
  await cell("scheduled_local").fill("05:10");
  await cell("actual_local").fill("05:20");
  await cell("pax_pob").fill("150");
  // Passengers by nationality (Kathmandu and Dhaka only); cargo in and out in kg.
  await cell("pax_nepali").fill("120");
  await cell("pax_foreign").fill("30");
  await cell("cargo_in_kg").fill("1250.5");
  await cell("cargo_out_kg").fill("300");
  await addServices(agent, flight, [["HANDLING", "1"], ["PAXSVC", "160"]]);
  // Flight details that change the charge are kept with the flight.
  await openSheet(agent, flight);
  const sheet = agent.getByRole("dialog");
  await expect(sheet.getByLabel("Type of flt")).toBeVisible();
  await expect(sheet.getByLabel("Configuration")).toHaveCount(0);
  await sheet.getByLabel("Type of flt").selectOption("VIP");
  await sheet.getByLabel("Air turn back").selectOption("NO_LOAD");
  await sheet.getByRole("button", { name: "Done" }).click();
  await agent.getByRole("button", { name: "Save", exact: true }).click();
  await expect(agent.getByText("1 flight(s) saved.")).toBeVisible();
  const agentRow = agent.locator("tr", { has: agent.locator(`input[value="${flight}"]`) });
  await expect(agent.getByText("VIP, ATB without load change (50%)").first()).toBeVisible();
  await expect(agentRow.locator('[data-col="pax_nepali"]')).toHaveValue("120");
  await expect(agentRow.locator('[data-col="cargo_in_kg"]')).toHaveValue("1250.5");

  // 2. The sector manager returns it: the passenger services do not match the load sheet.
  const manager = await signInAs(browser, USERS.manager, "/station/flight-log");
  await manager.getByLabel("Flight number", { exact: true }).fill(flight);
  const row = manager.locator("tr", { has: manager.locator(`input[value="${flight}"]`) });
  await agentRow.waitFor();
  await agent.getByRole("checkbox", { name: `Select ${flight}` }).check();
  await agent.getByRole("button", { name: "Verify by…" }).click();
  await agent.getByRole("dialog").getByLabel("Verified by").fill("Asha Gurung");
  await agent.getByRole("dialog").getByRole("button", { name: "Save verification" }).click();
  await agent.getByRole("button", { name: /^Verified/ }).click();
  await expect(agentRow.getByText("by Asha Gurung")).toBeVisible();
  await manager.reload();
  await manager.getByLabel("Flight number", { exact: true }).fill(flight);
  await manager.getByRole("button", { name: /^Verified/ }).click();
  await row.getByRole("button", { name: "Send back" }).click();
  const reason = "Load sheet shows 150 passengers; correct passenger services.";
  await manager.getByRole("dialog").getByRole("textbox").fill(reason);
  await manager.getByRole("dialog").getByRole("button", { name: "Return flight" }).click();
  await manager.getByRole("button", { name: /^Returned/ }).click();
  await expect(row.getByText("Returned", { exact: true })).toBeVisible();

  // 3. The station sees the reason, corrects the quantity (with the reason for the change) and verifies again.
  await agent.reload();
  await agent.getByRole("button", { name: /^Returned/ }).click();
  await expect(agent.getByText(reason).first()).toBeVisible();
  await openSheet(agent, flight);
  await agent.getByRole("dialog").getByLabel("Passenger services, quantity used").fill("150");
  await agent.getByRole("dialog").getByRole("button", { name: "Done" }).click();
  await agent.getByRole("button", { name: "Save", exact: true }).click();
  await agent.getByRole("dialog").getByRole("textbox").fill("Passenger services set to the load sheet count");
  await agent.getByRole("dialog").getByRole("button", { name: "Save changes" }).click();
  await expect(agent.getByText("1 flight(s) saved.")).toBeVisible();
  await agent.getByRole("button", { name: /^Not verified/ }).click();
  await agent.getByRole("checkbox", { name: `Select ${flight}` }).check();
  await agent.getByRole("button", { name: "Verify by…" }).click();
  await agent.getByRole("dialog").getByLabel("Verified by").fill("Asha Gurung");
  await agent.getByRole("dialog").getByRole("button", { name: "Save verification" }).click();
  await agent.getByRole("button", { name: /^Verified/ }).click();
  await expect(agentRow.getByText("Verified", { exact: true })).toBeVisible();
  await expect(agent.locator("tr", { hasText: "Used: Ramp handling 1; Passenger services 150." }).first()).toBeVisible();

  // 4. The administrator sees the edit and its reason in the audit history.
  const admin = await signInAs(browser, USERS.admin, "/admin/audit");
  await expect(admin.getByText("Passenger services set to the load sheet count").first()).toBeVisible();
});
