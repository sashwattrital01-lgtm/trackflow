import { test, expect } from "@playwright/test";
import { capture, downloads, layout, theme } from "./check";
test("catalog filters, trend and exports", async ({ page, request }, info) => {
  const m = await (await request.get("/v1/meta")).json();
  await page.goto("/");
  const count = page.locator(".metric strong").first();
  await expect(count).toHaveText(
    m.row_counts.clean_rows.toLocaleString("en-US"),
  );
  await expect(page.locator("tbody tr")).toHaveCount(10);
  await capture(page, info.project.name);
  await downloads(page, m.run_id);
  await page.getByRole("button", { name: "Artists", exact: true }).click();
  await page.locator(".plot button").first().click();
  await expect(page.locator(".readout")).toContainText(
    m.filter_options.date_min.slice(0, 4),
  );
  await page.getByRole("button", { name: "Filter Rock" }).click();
  const data = await (await request.get("/v1/summary?genre_group=Rock")).json();
  await expect(count).toHaveText(data.kpis.track_count.toLocaleString("en-US"));
  await page.getByLabel("Minimum length").press("ArrowRight");
  await expect(page.locator(".filters")).toContainText("0:15");
  await page.getByLabel("Added from").fill("2013-01-01");
  await page.getByLabel("Added through").fill("2012-12-31");
  await expect(page.getByText(/Enter a date range/)).toBeVisible();
  await page.getByRole("button", { name: "Reset" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(10);
  await page.getByRole("button", { name: "Length", exact: true }).click();
  await expect(page.locator("tbody tr")).toHaveCount(10);
  await theme(page);
});
test("period comparison and audit", async ({ page, request }) => {
  await page.goto("/");
  await page.getByText("Cohort drift").click();
  const drift = await (await request.get("/v1/drift")).json();
  await expect(page.locator(".callout")).toContainText(
    drift.reference_tracks.toLocaleString("en-US"),
  );
  await page.getByLabel("Group by").selectOption("license_family");
  await downloads(page, drift.run_id);
  await page.getByLabel("Reference to").fill("2014-12-31");
  await expect(page.getByText(/non-overlapping/)).toBeVisible();
  await page.getByText("Reset dates").click();
  await expect(page.getByText("Distribution changes")).toBeVisible();
  await layout(page);
  await page.getByText("Data quality", { exact: true }).click();
  await expect(page.getByText("Totals reconcile")).toBeVisible();
  await layout(page);
});
