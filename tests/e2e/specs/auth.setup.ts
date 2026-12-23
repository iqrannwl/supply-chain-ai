import { expect, test as setup } from "@playwright/test";

import { signIn, USERS } from "./helpers";

for (const [name, email] of Object.entries(USERS)) {
  setup(`sign in as ${name}`, async ({ page }) => {
    await signIn(page, email);
    await expect(page.getByText(email)).toBeVisible();
    await page.context().storageState({ path: `.auth/${name}.json` });
  });
}
