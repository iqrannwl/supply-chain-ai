import { expect, test } from "@playwright/test";

import { field, uniqueSku } from "./helpers";

test.describe("catalog manager", () => {
  test.use({ storageState: ".auth/catalog.json" });

  test("creates, finds, edits and deactivates a product", async ({ page }) => {
    const sku = uniqueSku("E2E");

    // create — the category's inherited attributes appear once a category is chosen
    await page.goto("/catalog/products");
    await page.getByRole("link", { name: "New product" }).click();
    await expect(page).toHaveURL(/\/catalog\/products\/new$/);
    await field(page, "SKU").fill(sku);
    await field(page, "Name").fill("E2E test bearing");
    await field(page, "Category").selectOption({ label: "— Ball bearings (BALL-BEARINGS)" });
    await field(page, "Base unit").selectOption({ label: "Each (EA)" });
    await field(page, "Bore (mm) *").fill("35");
    await field(page, "Material").selectOption("ceramic");
    await page.getByRole("button", { name: "Create product" }).click();

    const heading = page.getByRole("heading", { name: sku });
    await expect(heading).toBeVisible();
    await expect(heading).toContainText("active");
    await expect(page.getByText("Bore (mm)").filter({ visible: true })).toBeVisible();

    // add a case of 10 and a barcode
    await field(page, "Add unit").selectOption({ label: "Case (CS)" });
    await field(page, "EA per unit").fill("10");
    await page.getByRole("button", { name: "Add unit" }).click();
    await expect(page.getByRole("cell", { name: /Case \(CS\)/ })).toBeVisible();
    await field(page, "Barcode").fill(`BC-${sku}`);
    await field(page, "Type").selectOption("internal");
    await page.getByRole("button", { name: "Add barcode" }).click();
    await expect(page.getByText(`BC-${sku}`).filter({ visible: true })).toBeVisible();

    // find it by SKU and by barcode-free search on name
    await page.goto("/catalog/products");
    await field(page, "Search by SKU or name").fill(sku.toLowerCase());
    await page.getByRole("button", { name: "Search" }).click();
    const row = page.getByRole("row", { name: new RegExp(sku) });
    await expect(row).toHaveCount(1);
    await row.getByRole("link", { name: sku }).click();

    // edit
    await page.getByRole("link", { name: "Edit" }).click();
    await expect(page).toHaveURL(/\/edit$/);
    await field(page, "Name").fill("E2E test bearing, renamed");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(
      page.getByText("E2E test bearing, renamed").filter({ visible: true }),
    ).toBeVisible();

    // deactivate
    await page.getByRole("button", { name: "Deactivate" }).click();
    await expect(page.getByRole("heading", { name: sku })).toContainText("inactive");
    await expect(page.getByRole("button", { name: "Activate" })).toBeVisible();
  });

  test("a duplicate SKU is reported on the field and the input is kept", async ({ page }) => {
    await page.goto("/catalog/products/new");
    await field(page, "SKU").fill("brg-6200"); // BRG-6200 exists in the demo catalog
    await field(page, "Name").fill("Duplicate");
    await field(page, "Category").selectOption({ label: "Safety equipment (SAFETY)" });
    await field(page, "Base unit").selectOption({ label: "Each (EA)" });
    await page.getByRole("button", { name: "Create product" }).click();
    await expect(page.getByText("this value is already used")).toBeVisible();
    await expect(field(page, "SKU")).toHaveValue("brg-6200");
    await expect(field(page, "Name")).toHaveValue("Duplicate");
  });
});

test.describe("buyer (read-only catalog)", () => {
  test.use({ storageState: ".auth/buyer.json" });

  test("can browse but sees no change controls", async ({ page }) => {
    await page.goto("/catalog/products");
    await expect(page.getByRole("row", { name: /BRG-6200/ })).toBeVisible();
    await expect(page.getByRole("link", { name: "New product" })).toHaveCount(0);
    await page.getByRole("link", { name: "BRG-6200" }).click();
    await expect(page.getByRole("heading", { name: /BRG-6200/ })).toBeVisible();
    await expect(page.getByRole("link", { name: "Edit" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Deactivate" })).toHaveCount(0);
  });
});
