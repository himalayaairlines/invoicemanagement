import { expect, Page, test } from "@playwright/test";
import { addServices, openSheet, fixture, ktmDate, signInAs, uniqueFlight, USERS } from "./helpers";

const rowOf = (page: Page, flight: string) => page.locator("tr", { has: page.locator(`input[value="${flight}"]`) });

test.describe("Station flight log", () => {
  test("entry that keeps values on errors, save, verify by name, and a correction with a reason", async ({ browser }) => {
    const page = await signInAs(browser, USERS.agent, "/station/flight-log");
    const flight = uniqueFlight();

    // Station, period and time zone are prominent; the period defaults to the last 7 days.
    await expect(page.getByTestId("station-code")).toHaveText("KTM");
    await expect(page.getByLabel("To", { exact: true })).toHaveValue(ktmDate());
    await expect(page.getByLabel("From", { exact: true })).toHaveValue(ktmDate(-6));
    await expect(page.getByTestId("station-tz")).toContainText("Asia/Kathmandu (UTC+05:45)");
    await expect(page.getByRole("link", { name: "Administration" })).toHaveCount(0);

    await page.getByRole("button", { name: "Add flight", exact: true }).first().click();
    const cell = (col: string) => page.locator(`[data-col="${col}"]`).last();
    await expect(cell("flight_number")).toBeFocused();
    await page.keyboard.type(flight);
    await expect(cell("departure_date")).toHaveValue(ktmDate());
    await cell("route_from").fill("ktm");
    await cell("route_to").fill("doh");
    await expect(cell("route_from")).toHaveValue("KTM");
    await expect(rowOf(page, flight).getByText("Departure", { exact: true })).toBeVisible();
    // Registration is chosen from the airline's aircraft; the type follows it.
    await cell("aircraft_reg").selectOption("9N-AJK");
    await expect(rowOf(page, flight).getByTestId("aircraft-type")).toHaveText("A319");
    await cell("aircraft_reg").selectOption("9N-ALM");
    await expect(rowOf(page, flight).getByTestId("aircraft-type")).toHaveText("A320");
    await cell("scheduled_local").fill("2570");          // invalid time
    await cell("actual_local").fill("06:31");
    await cell("pax_pob").fill("15o");                   // invalid count
    await page.keyboard.press("Control+s");

    // Validation fails: messages are shown, nothing typed is lost.
    await expect(page.getByRole("alert").filter({ hasText: "need attention" })).toBeVisible();
    await expect(page.getByRole("alert").filter({ hasText: "24-hour HH:MM" })).toBeVisible();
    await expect(cell("flight_number")).toHaveValue(flight);
    await expect(cell("scheduled_local")).toHaveValue("2570");
    await expect(cell("scheduled_local")).toHaveAttribute("aria-invalid", "true");
    await expect(cell("pax_pob")).toHaveValue("15o");
    await expect(page.getByText("1 unsaved")).toBeVisible();

    await cell("scheduled_local").fill("06:10");
    await expect(rowOf(page, flight).locator(".utc").filter({ hasText: "UTC" }).first()).toHaveText("00:25 UTC");
    await cell("pax_pob").fill("150");
    await cell("cargo_in_kg").fill("120");
    await cell("cargo_out_kg").fill("80");
    await addServices(page, flight, [["HANDLING", "1"], ["PAXSVC", "150"]]);
    await expect(page.getByText("Used: Ramp handling 1; Passenger services 150.").first()).toBeVisible();

    await page.keyboard.press("Control+s");
    await expect(page.getByText("1 flight(s) saved.")).toBeVisible();
    const row = rowOf(page, flight);
    await expect(row.getByText("Not verified")).toBeVisible();
    await expect(row.locator('[data-col="cargo_out_kg"]')).toHaveValue("80");
    await expect(row.getByTestId("row-amount")).not.toHaveText("—");

    // Verify by: the station types the name of the person who checked the services.
    await row.getByRole("checkbox", { name: `Select ${flight}` }).check();
    await page.getByRole("button", { name: "Verify by…" }).click();
    const verify = page.getByRole("dialog");
    await verify.getByRole("button", { name: "Save verification" }).click();
    await expect(verify.getByText("Type the name of the person who verified.")).toBeVisible();
    await verify.getByLabel("Verified by").fill("Ram Thapa");
    await verify.getByRole("button", { name: "Save verification" }).click();
    // A verified flight is listed under Verified only.
    await expect(row).toHaveCount(0);
    await page.getByRole("button", { name: /^Verified/ }).click();
    await expect(row.getByText("Verified", { exact: true })).toBeVisible();
    await expect(row.getByText("by Ram Thapa")).toBeVisible();

    // A saved flight can still be corrected, with a reason; a verified one must then be verified again.
    await row.locator('[data-col="pax_pob"]').fill("151");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    const why = page.getByRole("dialog");
    await expect(why).toContainText("must be verified again");
    await why.getByRole("textbox").fill("Child count corrected from the load sheet");
    await why.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("1 flight(s) saved.")).toBeVisible();
    await page.getByRole("button", { name: /^Not verified/ }).click();
    await expect(row.getByText("Not verified")).toBeVisible();
    await expect(row.locator('[data-col="pax_pob"]')).toHaveValue("151");

    // Search by flight number within the period.
    await page.getByLabel("Flight number", { exact: true }).fill(flight);
    await expect(page.locator('[data-col="flight_number"]')).toHaveCount(1);
  });

  test("return flight: both legs at once, services on the departure only, not-used needs a reason", async ({ browser }) => {
    const page = await signInAs(browser, USERS.agent, "/station/flight-log");
    const out = uniqueFlight(), back = uniqueFlight();
    await page.getByRole("button", { name: "Add return flight" }).click();
    const dlg = page.getByRole("dialog");
    await dlg.getByLabel("Other airport").fill("doh");
    await dlg.getByLabel("Registration").selectOption("9N-ALV");
    await dlg.getByLabel("Type of flt").selectOption("CHARTER");
    await dlg.locator("#rt-out-flt").fill(out);
    await dlg.locator("#rt-back-flt").fill(back);
    await dlg.getByRole("button", { name: "Add both legs" }).click();

    // Outbound leaves KTM, the return arrives in KTM; both are selected.
    await expect(rowOf(page, out).locator('[data-col="route_from"]')).toHaveValue("KTM");
    await expect(rowOf(page, back).locator('[data-col="route_to"]')).toHaveValue("KTM");
    await expect(rowOf(page, back).getByText("Arrival", { exact: true })).toBeVisible();
    await expect(page.getByText("2 flight(s) selected")).toBeVisible();
    for (const f of [out, back]) await rowOf(page, f).locator('[data-col="scheduled_local"]').fill("09:00");

    // Both ticked: the same service sheet, one segment at a time, and a service can go on every segment.
    await page.getByRole("button", { name: "Add services", exact: true }).first().click();
    const sheet = page.getByRole("dialog");
    await expect(sheet.getByRole("button", { name: new RegExp(`^Segment 2: ${back}`) })).toBeVisible();
    await sheet.getByRole("button", { name: new RegExp(`^Segment 1: ${out}`) }).click();
    await sheet.getByLabel("Service used", { exact: true }).selectOption("HANDLING");
    await sheet.getByLabel("Add to every segment").check();
    await sheet.getByRole("button", { name: "Add service", exact: true }).click();
    // Kathmandu is invoiced on the departure: the service stays off the arrival, which records cargo in only.
    await sheet.getByRole("button", { name: "Total of 2 flights" }).click();
    await expect(sheet.getByTestId("total-HANDLING")).toHaveText("1");
    await sheet.getByRole("button", { name: new RegExp(`^Segment 2: ${back}`) }).click();
    await expect(sheet.getByTestId("arrival-note")).toContainText("Every other service goes on the departure flight");
    await sheet.getByRole("button", { name: "Done" }).click();
    await expect(page.getByText("Used: Ramp handling 1.")).toHaveCount(1);

    // A service marked not used needs the reason: the sheet opens on the flight concerned.
    await addServices(page, out, [["GPU", "1"]]);
    await openSheet(page, out);
    await page.getByRole("dialog").getByLabel("Ground power unit, not used").check();
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Say why" }).first()).toBeVisible();
    await expect(page.getByRole("dialog")).toContainText(`Services for ${out}`);
    await page.getByRole("dialog").getByLabel("Ground power unit, reason not used").fill("APU was running");
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText("2 flight(s) saved.")).toBeVisible();
    await expect(page.getByText(/Not used: Ground power unit \(APU was running\)/).first()).toBeVisible();

    // The amount of the selected flights is added up.
    for (const f of [out, back]) await rowOf(page, f).getByRole("checkbox").check();
    await expect(page.getByTestId("selected-total")).toContainText(/\d/);
  });

  test("returned record shows the reason", async ({ browser }) => {
    const page = await signInAs(browser, USERS.agent, "/station/flight-log");
    await page.getByRole("button", { name: /^Returned/ }).click();
    await expect(page.getByText("Returned:")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Returned/ })).toContainText("1");
  });

  test("Excel import preview shows row-level errors before anything is saved", async ({ browser }) => {
    const page = await signInAs(browser, USERS.agent, "/station/flight-log");
    await page.getByRole("button", { name: "Import Excel" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Date for rows that have no departure or arrival date").fill(ktmDate(-1));
    await dialog.getByLabel("Workbook").setInputFiles(fixture("flight-log-import.xlsx"));

    await expect(dialog.getByText("2 row(s) ready, 1 with errors.")).toBeVisible();
    const bad = dialog.getByRole("row").filter({ hasText: "H9802" });
    await expect(bad.getByText("Error", { exact: true })).toBeVisible();
    await expect(bad).toContainText("8.45pm");                  // the entered value is shown, not discarded
    await expect(bad).toContainText("24-hour HH:MM");
    await expect(bad).toContainText("Whole number from 0 to 999");
    await expect(dialog.getByRole("row").filter({ hasText: "H9801" })).toContainText(/Will add|Will update/);

    await dialog.getByRole("button", { name: "Import 2 valid row(s)" }).click();
    await expect(page.getByText("2 row(s) imported.")).toBeVisible();
    await expect(page.locator('input[value="H9801"]')).not.toHaveCount(0);
    await expect(page.locator('input[value="H9802"]')).toHaveCount(0);
  });
});
