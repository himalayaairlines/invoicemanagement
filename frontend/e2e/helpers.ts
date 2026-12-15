import { Browser, expect, Page } from "@playwright/test";
import { fileURLToPath } from "node:url";

export const fixture = (name: string) => fileURLToPath(new URL(`./fixtures/${name}`, import.meta.url));

/** Opens a fresh browser context signed in as one of the seeded synthetic users (test stacks only). */
export async function signInAs(browser: Browser, name: string, path?: string): Promise<Page> {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto("/");
  await page.getByRole("button", { name: new RegExp(name) }).click();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  if (path) await page.goto(path);
  return page;
}

export const USERS = { agent: "Asha Gurung", manager: "Sita Tamang", admin: "Admin One", contracts: "Nirmala Adhikari", contracts2: "Rajan Basnet" };
// Random flight numbers so repeated runs on the same database never collide (H9 + 4 digits + a letter).
export const uniqueFlight = () => "H9" + String(Math.floor(1000 + Math.random() * 9000)) + "ABCDEFGHJKLMNPQRSTUVWXYZ"[Math.floor(Math.random() * 24)];
export const uniqueRef = (p: string) => `${p}-${Date.now().toString(36).toUpperCase()}`;

export function ktmDate(offsetDays = 0): string {
  const d = new Date(Date.now() + offsetDays * 86_400_000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kathmandu", year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
}

/** Open a flight's service sheet and pick each service used from the list with its quantity. */
/** Tick only this flight, then press Add services at the foot of the table. */
export async function openSheet(page: Page, flight: string) {
  const clear = page.getByRole("button", { name: "Clear selection" });
  if (await clear.isVisible()) await clear.click();
  await page.getByRole("checkbox", { name: `Select ${flight}`, exact: true }).check();
  await page.getByRole("button", { name: "Add services", exact: true }).first().click();
}

export async function addServices(page: Page, flight: string, items: [code: string, quantity: string][]) {
  await openSheet(page, flight);
  const sheet = page.getByRole("dialog");
  for (const [code, quantity] of items) {
    await sheet.getByLabel("Service used", { exact: true }).selectOption(code);
    await expect(sheet.getByLabel(/^Quantity/)).toBeFocused();
    await sheet.getByLabel(/^Quantity/).fill(quantity);
    await sheet.getByLabel(/^Quantity/).press("Enter");
  }
  await sheet.getByRole("button", { name: "Done" }).click();
}
