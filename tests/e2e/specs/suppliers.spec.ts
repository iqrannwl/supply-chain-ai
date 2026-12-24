import { expect, type Page, test } from "@playwright/test";

import { field, uniqueSku } from "./helpers";

// The approver test approves the supplier the first test submits.
test.describe.configure({ mode: "serial" });
let submittedCode = "";

/** A legal name unlike any other (duplicate detection compares names by similarity). */
function randomName(): string {
  return Array.from({ length: 3 }, () => Math.random().toString(36).slice(2, 8)).join(" ");
}

/** Create a supplier through the form and land on its page. */
async function createSupplier(page: Page, code: string, legalName: string) {
  await page.goto("/suppliers");
  await page.getByRole("link", { name: "New supplier" }).click();
  await expect(page).toHaveURL(/\/suppliers\/new$/);
  await field(page, "Code").fill(code);
  await field(page, "Legal name").fill(legalName);
  await field(page, "Country (ISO code)").fill("US");
  await field(page, "Default currency").fill("USD");
  await page.getByRole("button", { name: "Create supplier" }).click();
}

test.describe("buyer with tenant-wide supplier rights", () => {
  test.use({ storageState: ".auth/sourcing.json" });

  test("creates a supplier, adds a contact and submits it for approval", async ({ page }) => {
    const code = uniqueSku("SUP");
    await createSupplier(page, code, randomName());
    const heading = page.getByRole("heading", { name: code });
    await expect(heading).toBeVisible();
    await expect(heading).toContainText("draft");

    await field(page, "Name").fill("Erin Example");
    await field(page, "Email").fill("erin@e2e.example");
    await page.getByRole("button", { name: "Add contact" }).click();
    await expect(page.getByText("Erin Example").filter({ visible: true })).toBeVisible();

    await page.getByRole("button", { name: "Submit for approval" }).click();
    await expect(page.getByRole("heading", { name: code })).toContainText("pending approval");
    await expect(page.getByRole("link", { name: "Edit" })).toHaveCount(0);
    submittedCode = code;
  });

  test("warns about a possible duplicate and creates it only with a reason", async ({ page }) => {
    const code = uniqueSku("DUP");
    // The demo data has "Northwind Bearings Inc."; this name is close enough to be flagged.
    await createSupplier(page, code, "Northwind Bearings Incorporated");
    await expect(page.getByText(/Similar suppliers already exist/)).toBeVisible();
    // NWB, or (once earlier runs left up to 10 copies of this name) one of those copies.
    await expect(
      page.getByText(/\(Northwind Bearings Inc[^)]*\) has a similar legal name/),
    ).toBeVisible();
    await expect(field(page, "Code")).toHaveValue(code); // the input is kept

    await page.getByLabel(/create it anyway/).check();
    await field(page, "Reason (recorded in the audit log)").fill("separate subsidiary");
    await page.getByRole("button", { name: "Create supplier" }).click();
    await expect(page.getByRole("heading", { name: code })).toBeVisible();
    await expect(page.getByText("separate subsidiary").filter({ visible: true })).toBeVisible();
  });
});

test.describe("approver", () => {
  test.use({ storageState: ".auth/approver.json" });

  test("approves a supplier waiting for approval", async ({ page }) => {
    const code = submittedCode;
    expect(code).toMatch(/^SUP-/);
    await page.goto(`/suppliers?status=pending_approval&q=${code}`);
    await page.getByRole("link", { name: code }).click();
    await expect(page.getByRole("heading", { name: code })).toContainText("pending approval");
    await expect(page.getByRole("link", { name: "New supplier" })).toHaveCount(0);
    await page.getByRole("button", { name: "Approve" }).click();
    await expect(page.getByRole("heading", { name: code })).toContainText("approved");
  });
});

test.describe("buyer scoped to one legal entity", () => {
  test.use({ storageState: ".auth/buyer.json" });

  test("can browse suppliers but not change them", async ({ page }) => {
    await page.goto("/suppliers");
    await expect(page.getByRole("heading", { name: "Suppliers" })).toBeVisible();
    await expect(page.getByRole("link", { name: "New supplier" })).toHaveCount(0);
    await page.getByRole("link", { name: "NWB" }).click();
    await expect(page.getByRole("heading", { name: "NWB" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add contact" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Archive" })).toHaveCount(0);
  });
});
