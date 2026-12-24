import { expect, type Page, test } from "@playwright/test";

import { field } from "./helpers";

/** Warehouse codes may not contain "-" (it separates location path segments). */
function warehouseCode(): string {
  return `E2E${Date.now().toString(36).toUpperCase()}`;
}

function row(page: Page, text: string) {
  return page.getByRole("row").filter({ hasText: text }).filter({ visible: true });
}

test.describe("tenant admin", () => {
  test.use({ storageState: ".auth/admin.json" });

  test("creates a warehouse and builds its locations", async ({ page }) => {
    const code = warehouseCode();
    await page.goto("/warehouses");
    await page.getByRole("link", { name: "New warehouse" }).click();
    await field(page, "Site").selectOption({ label: "Chicago DC (CHI)" });
    await field(page, "Code").fill(code);
    await field(page, "Name").fill("E2E warehouse");
    await page.getByRole("button", { name: "Create warehouse" }).click();

    const heading = page.getByRole("heading", { name: code });
    await expect(heading).toBeVisible();
    await expect(heading).toContainText("active");
    // TC-WH-04: receiving, quarantine and transit come with the warehouse
    await expect(page.getByRole("link", { name: `${code}-RECEIVING` })).toBeVisible();
    await expect(page.getByRole("link", { name: `${code}-QUARANTINE` })).toBeVisible();

    // a zone at the top level, then numbered bins inside it
    await field(page, "Code").last().fill("A");
    await page.getByRole("button", { name: "Add location", exact: true }).click();
    await expect(page.getByText(`${code}-A added.`)).toBeVisible();
    await page.getByRole("link", { name: "A", exact: true }).click();
    await expect(page.getByRole("navigation", { name: "Location path" })).toContainText(
      `${code}-A`,
    );
    await field(page, "Prefix").fill("B");
    await field(page, "From").fill("1");
    await field(page, "To").fill("5");
    await page.getByRole("button", { name: "Add locations" }).click();
    await expect(page.getByText("5 locations added (B01 to B05).")).toBeVisible();
    await expect(row(page, "B05")).toBeVisible();

    // TC-WH-02: the same code twice under one parent is refused, input kept
    await field(page, "Code").last().fill("B01");
    await page.getByRole("button", { name: "Add location", exact: true }).click();
    await expect(page.getByText(/already used in this parent: B01/)).toBeVisible();
    await expect(field(page, "Code").last()).toHaveValue("B01");

    // deactivate one bin and delete another (never used, so it may be deleted)
    await page.getByRole("button", { name: `Deactivate ${code}-A-B02` }).click();
    await expect(row(page, "B02")).toContainText("inactive");
    page.once("dialog", (dialog) => void dialog.accept());
    await page.getByRole("button", { name: `Delete ${code}-A-B03` }).click();
    await expect(row(page, "B03")).toHaveCount(0);

    // search by path across the warehouse
    await page.goto(`/warehouses?q=${code}`);
    await page.getByRole("link", { name: code }).click();
    await page.getByLabel("Search locations by path or name").fill("A-B0");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(row(page, `${code}-A-B01`)).toBeVisible();
    await expect(row(page, `${code}-A-B04`)).toBeVisible();
  });

  test("edits a location and grants a warehouse-only role", async ({ page }) => {
    const code = warehouseCode();
    await page.goto("/warehouses/new");
    await field(page, "Site").selectOption({ label: "Hamburg DC (HAM)" });
    await field(page, "Code").fill(code);
    await field(page, "Name").fill("E2E Hamburg");
    await page.getByRole("button", { name: "Create warehouse" }).click();
    await expect(page.getByRole("heading", { name: code })).toBeVisible();
    await expect(page.getByText("Europe/Berlin").first()).toBeVisible(); // from the site

    await field(page, "Level").first().selectOption("rack");
    await field(page, "Code").last().fill("R1");
    await page.getByRole("button", { name: "Add location", exact: true }).click();
    await page.getByRole("link", { name: `Details of ${code}-R1` }).click();
    await expect(page.getByRole("heading", { name: `${code}-R1` })).toBeVisible();
    await field(page, "Code").fill("R7");
    await field(page, "Attributes (one key = value per line)").fill("max_pallets = 4");
    await page.getByRole("button", { name: "Save location" }).click();
    await expect(page.getByRole("heading", { name: `${code}-R7` })).toBeVisible();
    await expect(page.getByText("Saved.")).toBeVisible();
    await expect(field(page, "Attributes (one key = value per line)")).toHaveValue(
      "max_pallets = 4",
    );

    await page.getByRole("link", { name: `${code} locations` }).click();
    await field(page, "Person").selectOption({ label: "Abe Approver (approver@acme.example)" });
    await field(page, "Role").selectOption({ label: "Warehouse operator" });
    await page.getByRole("button", { name: "Grant for this warehouse" }).click();
    const grant = page.getByRole("listitem").filter({ hasText: "Abe Approver" });
    await expect(grant.filter({ hasText: "this warehouse" })).toBeVisible();
    await page.getByRole("button", { name: "Remove warehouse_operator from Abe Approver" }).click();
    await expect(grant.filter({ hasText: "this warehouse" })).toHaveCount(0);
  });
});

test.describe("warehouse operator scoped to one warehouse", () => {
  test.use({ storageState: ".auth/operator.json" });

  test("sees only that warehouse and cannot change locations", async ({ page }) => {
    await page.goto("/warehouses");
    await expect(page.getByRole("link", { name: "CHI1" })).toBeVisible();
    await expect(page.getByRole("link", { name: "HAM1" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "New warehouse" })).toHaveCount(0);
    await page.getByRole("link", { name: "CHI1" }).click();
    await page.getByRole("link", { name: "A", exact: true }).click();
    await expect(row(page, "01")).toBeVisible();
    await expect(page.getByRole("button", { name: "Add location", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Deactivate/ })).toHaveCount(0);
  });
});
