import { expect, type Locator, type Page } from "@playwright/test";

/** Synthetic demo users from infrastructure/docker/keycloak/realm-scai.json. */
export const USERS = {
  catalog: "catalog@acme.example",
  buyer: "buyer@acme.example",
  sourcing: "sourcing@acme.example",
  approver: "approver@acme.example",
  admin: "admin@acme.example",
  operator: "operator@acme.example",
} as const;

export function password(): string {
  const value = process.env.E2E_PASSWORD;
  if (!value) throw new Error("set E2E_PASSWORD (the local demo users' password)");
  return value;
}

/** Sign in through the local identity provider, then land on the home page. */
export async function signIn(page: Page, email: string): Promise<void> {
  await page.goto("/auth/login?returnTo=/");
  await page.getByLabel("Username or email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password());
  await page.getByRole("button", { name: "Sign In" }).click();
  await expect(page).toHaveURL(/\/$/);
}

export function uniqueSku(prefix: string): string {
  return `${prefix}-${Date.now().toString(36).toUpperCase()}`;
}

/**
 * A form control by its exact label, ignoring hidden copies: with cacheComponents, Next.js keeps
 * the previous page mounted (hidden) for back navigation, so its fields still exist in the DOM.
 */
export function field(page: Page, label: string): Locator {
  return page.getByLabel(label, { exact: true }).filter({ visible: true });
}
