import { expect, test } from "@playwright/test";

test.describe("AM/PM Meridiem Clarification Regression (Browser E2E)", () => {
  test("resolving 8:00 PM schedules 8:00 PM IST (never 10:00 PM) and propagates to dependent reminder and WhatsApp draft", async ({
    page,
    request,
  }) => {
    const seedRes = await request.post("/api/v1/contacts/seed-demo");
    expect(seedRes.ok()).toBe(true);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/home");
    await expect(page.getByRole("heading", { level: 1, name: "YOUR VOICE. YOUR CONTROL." })).toBeVisible();

    const instructionBox = page.getByLabel("Your instruction");
    await instructionBox.fill(
      "Tomorrow 8 o'clock dentist appointment add karo, Aman ko WhatsApp par bata do, aur ek ghante pehle reminder laga dena.",
    );
    await page.getByRole("button", { name: /Review my plan/i }).click();

    await expect(page.getByText(/Answer 1 question before approving/i)).toBeVisible();
    await page.getByRole("button", { name: /8:00 PM \(Evening\)/i }).click();

    await expect(page.getByText(/Answer 1 question before approving/i)).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Approve all pending/i })).toBeVisible();
    await expect(page.getByText(/8:00 pm/i).first()).toBeVisible();
    await expect(page.getByText(/7:00 pm/i).first()).toBeVisible();
    await expect(page.getByText(/8:00 PM IST/i).first()).toBeVisible();
    await expect(page.getByText(/10:00 PM IST/i)).toHaveCount(0);
  });
});
