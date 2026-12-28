import { expect, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
export async function layout(page: Page) {
  await expect(page.locator("body")).not.toContainText(
    "This view couldn’t load",
  );
  await expect(page.locator("[role=alert]")).toHaveCount(0);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  ).toBeTruthy();
}
export async function capture(page: Page, view: string) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(
      [...document.images].map((img) => img.decode().catch(() => {})),
    );
  });
  await layout(page);
  if (process.env.CAPTURE)
    await page.screenshot({
      path: "docs/" + view + ".png",
      animations: "disabled",
    });
}
export async function downloads(page: Page, run: string) {
  for (const ext of ["csv", "pdf"]) {
    const [d] = await Promise.all([
      page.waitForEvent("download"),
      page
        .getByRole("button", { name: "Download " + ext.toUpperCase() })
        .first()
        .click(),
    ]);
    expect(d.suggestedFilename()).toContain(run);
    const bytes = await readFile(await d.path());
    expect(bytes.length).toBeGreaterThan(100);
    if (ext === "pdf") expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
    expect(bytes.toString("latin1")).toContain(run);
  }
}
export async function theme(page: Page) {
  await page.getByRole("button", { name: "Dark mode" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await layout(page);
  await page.getByRole("button", { name: "Light mode" }).click();
}
