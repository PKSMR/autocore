import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const skipAxeOnFirefox =
  process.env.PLAYWRIGHT_BROWSER === "firefox" &&
  process.env.PLAYWRIGHT_SKIP_AXE_ON_FIREFOX === "1";

async function runAxeAudit(page: Page, contextName: string) {
  if (skipAxeOnFirefox) {
    return;
  }
  const builder = new AxeBuilder({ page }).withTags([
    "wcag2a",
    "wcag2aa",
    "wcag21a",
    "wcag21aa",
    "wcag22aa",
  ]);
  if (process.env.PLAYWRIGHT_BROWSER === "firefox") {
    builder.setLegacyMode(true);
  }
  const results = await builder.analyze();
  expect(
    results.violations,
    `Accessibility violations in ${contextName}: ${JSON.stringify(results.violations, null, 2)}`,
  ).toEqual([]);
}

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const metrics = await page.evaluate(() => {
    const innerWidth = window.innerWidth;
    const offenders: string[] = [];
    for (const el of Array.from(document.querySelectorAll("*"))) {
      const rect = el.getBoundingClientRect();
      if (rect.right > innerWidth + 1) {
        offenders.push(
          `${el.tagName}.${String(el.className).slice(0, 40)} right=${Math.round(rect.right)} (${(el.textContent || "").trim().slice(0, 30)})`,
        );
      }
    }
    return {
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth,
      offenders: offenders.slice(0, 5),
    };
  });
  expect(
    metrics.scrollWidth,
    `Horizontal overflow in ${label}: scrollWidth=${metrics.scrollWidth}, innerWidth=${metrics.innerWidth}, offenders=${JSON.stringify(metrics.offenders)}`,
  ).toBeLessThanOrEqual(metrics.innerWidth);
}

async function cleanupOpenModeData(request: APIRequestContext) {
  try {
    const eligibleRes = await request.get("/api/v1/undo/eligible?limit=100");
    if (eligibleRes.ok()) {
      const targets = (await eligibleRes.json()) as Array<{
        action_id: string;
        target_updated_at?: string | null;
      }>;
      for (const target of targets) {
        await request.post("/api/v1/undo", {
          data: {
            action_id: target.action_id,
            expected_target_updated_at: target.target_updated_at ?? null,
            cancel_linked_reminders: true,
          },
        });
      }
    }

    const contactsRes = await request.get("/api/v1/contacts");
    if (contactsRes.ok()) {
      const contacts = (await contactsRes.json()) as Array<{ id: string }>;
      for (const contact of contacts) {
        await request.delete(`/api/v1/contacts/${contact.id}`);
      }
    }

    const templatesRes = await request.get("/api/v1/templates");
    if (templatesRes.ok()) {
      const templates = (await templatesRes.json()) as Array<{ id: string }>;
      for (const tpl of templates) {
        await request.delete(`/api/v1/templates/${tpl.id}`);
      }
    }

    await request.delete("/api/v1/history");
    await request.post("/api/v1/preferences/reset");
  } catch {
    // Best-effort cleanup during teardown
  }
}

test.describe("Operation Omega Stage B/C Browser Acceptance", () => {
  test("PWA shell, onboarding, Hindi UI (<html lang='hi'>), Guided Mode, templates, calendar conflicts, retrieval, briefing, undo, data portability, Axe WCAG 2.2 AA, and 320px reflow", async ({
    page,
    request,
  }, testInfo) => {
    const sessionRes = await request.get("/api/v1/auth/session");
    expect(sessionRes.ok()).toBe(true);
    const session = (await sessionRes.json()) as { auth_required: boolean };
    test.skip(
      session.auth_required,
      "Open-mode acceptance test skipped while protected demo mode is active.",
    );

    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    const unexpectedServerErrors: string[] = [];

    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => {
      pageErrors.push(err.message);
    });
    page.on("response", (res) => {
      if (res.status() >= 400) {
        unexpectedServerErrors.push(`${res.status()} ${res.url()}`);
      }
    });

    try {
      // 1. Verify PWA manifest, icons, and service worker bypass rules
      const manifestRes = await request.get("/manifest.webmanifest");
      expect(manifestRes.status()).toBe(200);
      const manifest = (await manifestRes.json()) as {
        name: string;
        short_name: string;
        display: string;
        start_url: string;
        scope: string;
        icons: Array<{ src: string; sizes: string; type: string }>;
      };
      expect(manifest.name).toBe("AutoCore");
      expect(manifest.short_name).toBe("AutoCore");
      expect(manifest.display).toBe("standalone");
      expect(manifest.start_url).toBe("/");
      expect(manifest.scope).toBe("/");
      expect(manifest.icons.some((icon) => icon.sizes === "192x192")).toBe(true);
      expect(manifest.icons.some((icon) => icon.sizes === "512x512")).toBe(true);

      for (const icon of manifest.icons) {
        const iconRes = await request.get(icon.src);
        expect(iconRes.status(), `Icon fetch failed for ${icon.src}`).toBe(200);
        expect((await iconRes.body()).byteLength).toBeGreaterThan(50);
      }

      const swRes = await request.get("/sw.js");
      expect(swRes.status()).toBe(200);
      const swText = await swRes.text();
      expect(swText).toContain('pathname.startsWith("/api/")');
      expect(swText).toContain('method !== "GET"');
      expect(swText).toContain(".ics");

      // 2. Load Home, verify Onboarding Guide & Axe audit, then complete onboarding
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/#/home");
      await expect(
        page.getByRole("heading", { level: 1, name: "YOUR VOICE. YOUR CONTROL." }),
      ).toBeVisible();
      await expect(page.getByRole("heading", { name: "Welcome to AutoCore" })).toBeVisible();
      await runAxeAudit(page, "Home Onboarding (1440x900)");

      // Check service worker registration & Cache Storage privacy (never caches /api/ or private records)
      const cacheInspection = await page.evaluate(async () => {
        let swState = "unsupported";
        if ("serviceWorker" in navigator) {
          try {
            const reg = await navigator.serviceWorker.getRegistration("/");
            swState = reg ? (reg.active ? "activated" : "registered") : "pending";
          } catch {
            swState = "error";
          }
        }
        const cachedUrls: string[] = [];
        const cacheNames: string[] = [];
        if ("caches" in window) {
          try {
            const keys = await caches.keys();
            cacheNames.push(...keys);
            for (const key of keys) {
              const cache = await caches.open(key);
              const reqs = await cache.keys();
              for (const req of reqs) {
                cachedUrls.push(req.url);
              }
            }
          } catch {
            // Ignore private-mode cache restriction
          }
        }
        return { swState, cacheNames, cachedUrls };
      });
      expect(["activated", "registered", "pending", "unsupported"]).toContain(
        cacheInspection.swState,
      );
      for (const cachedUrl of cacheInspection.cachedUrls) {
        const u = new URL(cachedUrl);
        expect(u.pathname.startsWith("/api/")).toBe(false);
        expect(u.pathname.toLowerCase().endsWith(".ics")).toBe(false);
        expect(u.pathname.toLowerCase()).not.toContain("/export/");
      }

      await page.getByRole("button", { name: "Start using AutoCore" }).click();
      await expect(page.getByRole("heading", { name: "Welcome to AutoCore" })).toHaveCount(0);

      // 3. Switch to Hindi UI (<html lang="hi">) + verify localized shell & Axe audit
      await page.getByRole("button", { name: /हिं \(हिंदी\)/ }).click();
      await expect(page.locator("html")).toHaveAttribute("lang", "hi");
      await expect(page).toHaveTitle(/होम/);
      await expect(
        page.getByRole("heading", { level: 1, name: "आपकी आवाज़। आपका नियंत्रण।" }),
      ).toBeVisible();
      await expect(page.getByRole("link", { name: "कैलेंडर" })).toBeVisible();
      await runAxeAudit(page, "Home Hindi UI (1440x900)");

      // 4. Enable Guided Mode in Hindi, verify >= 44px targets, run 7-step task workflow + Undo
      const guidedToggle = page.getByRole("button", { name: "मार्गदर्शित मोड" });
      await guidedToggle.click();
      await expect(page.locator("html")).toHaveAttribute("data-assisted", "true");
      await expect(page.getByText(/चरण 1 \/ 7/)).toBeVisible();

      const guidedReviewBtn = page.getByRole("button", { name: /मेरी योजना देखें/i });
      const guidedBtnBox = await guidedReviewBtn.boundingBox();
      expect(guidedBtnBox).not.toBeNull();
      expect(guidedBtnBox!.height).toBeGreaterThanOrEqual(44);

      await page.getByLabel("आपका निर्देश").fill("Add task buy Stage C test kit");
      await guidedReviewBtn.click();

      await expect(page.getByText(/चरण 2 \/ 7/)).toBeVisible();
      await page.getByRole("button", { name: /आगे बढ़ें/i }).click();
      await expect(page.getByText(/चरण 4 \/ 7/)).toBeVisible();
      await page.getByRole("button", { name: /आगे बढ़ें/i }).click();
      await expect(page.getByText(/चरण 5 \/ 7/)).toBeVisible();
      await page.getByRole("button", { name: /सभी लंबित स्वीकृत करें/i }).click();
      await expect(page.getByText(/चरण 6 \/ 7/)).toBeVisible();
      await page.getByRole("button", { name: /स्वीकृत कार्य चलाएं/i }).click();
      await expect(page.getByText(/चरण 7 \/ 7/)).toBeVisible();
      await expect(page.getByRole("heading", { name: "परिणाम", exact: true })).toBeVisible();
      await runAxeAudit(page, "Home Guided Mode Hindi Step 7 Results (1440x900)");

      // Bounded Undo in ExecutionResults (Hindi)
      await page.getByRole("button", { name: "पूर्ववत करें" }).first().click();
      const undoDialog = page.getByRole("dialog", { name: "पूर्ववत करने की पुष्टि करें" });
      await expect(undoDialog).toBeVisible();
      await undoDialog.getByRole("button", { name: "कार्य पूर्ववत करें" }).click();
      await expect(page.getByText("पूर्ववत किया गया")).toBeVisible();

      await page.getByRole("button", { name: "नया निर्देश शुरू करें" }).click();

      // Switch Guided Mode off and UI back to English for EN feature verification
      await page.getByRole("button", { name: "मार्गदर्शित मोड" }).click();
      await expect(page.locator("html")).toHaveAttribute("data-assisted", "false");
      await page.getByRole("button", { name: "EN (English)" }).click();
      await expect(page.locator("html")).toHaveAttribute("lang", "en");

      // 5. Create first calendar event (no reminders) so we can verify conflict detection + retrieval + briefing
      await page.getByLabel("Your instruction").fill("Schedule doctor checkup tomorrow at 3 PM");
      await page.getByRole("button", { name: /Review my plan/i }).click();
      await expect(page.getByRole("button", { name: /Approve all pending \(1\)/i })).toBeVisible();
      await page.getByRole("button", { name: /Approve all pending \(1\)/i }).click();
      await page.getByRole("button", { name: /Run approved actions \(1\)/i }).click();
      await expect(page.getByText(/Saved in AutoCore's local calendar/i)).toBeVisible();
      await page.getByRole("button", { name: /Start new command/i }).click();

      // 5b. 2-Step Server Confirmation Proposal via Voice Confirm (renew, cancel, then confirm without auto-executing)
      await page.getByLabel("Your instruction").fill("Add task verify Aegis confirmation flow");
      await page.getByRole("button", { name: /Review my plan/i }).click();
      await expect(page.getByRole("button", { name: /Approve all pending \(1\)/i })).toBeVisible();

      await page.getByRole("button", { name: /Voice Confirm/i }).click();
      await page.getByLabel(/Recognized confirmation transcript/i).fill("Approve all");
      await page.getByRole("button", { name: /Submit voice decision/i }).click();

      await expect(page.getByText("Confirm pending voice decision")).toBeVisible();
      await expect(page.getByText(/Bound to plan /i)).toBeVisible();
      await expect(page.getByText(/Expires at /i)).toBeVisible();
      await expect(page.getByRole("button", { name: /Approve all pending \(1\)/i })).toBeEnabled();

      await page.getByRole("button", { name: /Renew timer/i }).click();
      await expect(page.getByText("Confirm pending voice decision")).toBeVisible();
      await page.getByRole("button", { name: /Cancel proposal/i }).click();
      await expect(page.getByText("Confirm pending voice decision")).toHaveCount(0);
      await expect(page.getByRole("button", { name: /Approve all pending \(1\)/i })).toBeEnabled();

      await page.getByLabel(/Recognized confirmation transcript/i).fill("Approve all");
      await page.getByRole("button", { name: /Submit voice decision/i }).click();
      await expect(page.getByText("Confirm pending voice decision")).toBeVisible();
      await page.getByRole("button", { name: /Confirm decision/i }).click();
      await expect(page.getByRole("button", { name: /Run approved actions \(1\)/i })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Results" })).toHaveCount(0);

      await page.getByRole("button", { name: /Start new command/i }).click();
      await page.getByRole("button", { name: /Discard and start new/i }).click();

      // 6. Templates CRUD + invoke into fresh reviewable plan with Calendar Conflict warning
      await page.getByRole("button", { name: "New template" }).click();
      const tplDialog = page.getByRole("dialog", { name: "New template" });
      await expect(tplDialog).toBeVisible();
      await tplDialog.getByLabel("Template name").fill("Afternoon Dentist");
      await tplDialog
        .getByLabel("Command instruction")
        .fill("Schedule dentist checkup tomorrow at 3 PM");
      await tplDialog.getByRole("button", { name: "Save" }).click();
      await expect(page.getByRole("heading", { name: "Afternoon Dentist" })).toBeVisible();

      await page.getByRole("button", { name: "Review & run" }).first().click();
      await expect(page.getByRole("heading", { name: /Review your plan/i })).toBeVisible();
      await expect(page.getByText("Calendar overlap detected").first()).toBeVisible();
      await expect(page.getByText(/Overlaps with/i).first()).toBeVisible();
      await expect(page.getByRole("heading", { name: "Results" })).toHaveCount(0);
      await runAxeAudit(page, "Home Template Conflict Warning (1440x900)");

      // Discard the unexecuted conflicting plan
      await page.getByRole("button", { name: /Start new command/i }).click();

      // 5b. 2-Step Server Confirmation Proposal via Voice Confirm (renew, cancel, then confirm without auto-executing)
      await page.getByLabel("Your instruction").fill("Add task verify Aegis confirmation flow");
      await page.getByRole("button", { name: /Review my plan/i }).click();
      await expect(page.getByRole("button", { name: /Approve all pending \(1\)/i })).toBeVisible();

      await page.getByRole("button", { name: /Voice Confirm/i }).click();
      await page.getByLabel(/Recognized confirmation transcript/i).fill("Approve all");
      await page.getByRole("button", { name: /Submit voice decision/i }).click();

      await expect(page.getByText("Confirm pending voice decision")).toBeVisible();
      await expect(page.getByText(/Bound to plan /i)).toBeVisible();
      await expect(page.getByText(/Expires at /i)).toBeVisible();
      await expect(page.getByRole("button", { name: /Approve all pending \(1\)/i })).toBeEnabled();

      await page.getByRole("button", { name: /Renew timer/i }).click();
      await expect(page.getByText("Confirm pending voice decision")).toBeVisible();
      await page.getByRole("button", { name: /Cancel proposal/i }).click();
      await expect(page.getByText("Confirm pending voice decision")).toHaveCount(0);
      await expect(page.getByRole("button", { name: /Approve all pending \(1\)/i })).toBeEnabled();

      await page.getByLabel(/Recognized confirmation transcript/i).fill("Approve all");
      await page.getByRole("button", { name: /Submit voice decision/i }).click();
      await expect(page.getByText("Confirm pending voice decision")).toBeVisible();
      await page.getByRole("button", { name: /Confirm decision/i }).click();
      await expect(page.getByRole("button", { name: /Run approved actions \(1\)/i })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Results" })).toHaveCount(0);

      await page.getByRole("button", { name: /Start new command/i }).click();
      await page.getByRole("button", { name: /Discard and start new/i }).click();
      await page.getByRole("button", { name: /Discard and start new/i }).click();

      // 7. Read-only Retrieval query
      await page.getByLabel("Your instruction").fill("What is on my calendar tomorrow?");
      await page.getByRole("button", { name: /Review my plan/i }).click();
      await expect(page.getByRole("heading", { name: /Search results/i })).toBeVisible();
      await expect(page.getByText("Doctor Appointment").first()).toBeVisible();
      await runAxeAudit(page, "Home Retrieval Results (1440x900)");
      await page.getByRole("button", { name: "Close" }).first().click();

      // 8. Daily Briefing
      await page.getByRole("button", { name: "Daily Briefing" }).click();
      await expect(page.getByRole("heading", { name: "Today's briefing" })).toBeVisible();
      await expect(
        page.getByText(/Your schedule is clear for today|Daily briefing for/i),
      ).toBeVisible();
      await expect(page.getByText(/Next upcoming event/i).first()).toBeVisible();
      await runAxeAudit(page, "Home Daily Briefing (1440x900)");
      await page.getByRole("button", { name: "Close" }).first().click();

      // 9. Contacts aliases & pronunciation hint
      await page.getByRole("link", { name: "Contacts" }).click();
      await page.getByRole("button", { name: /Add contact/i }).click();
      const contactDialog = page.getByRole("dialog", { name: "Add contact" });
      await contactDialog.getByLabel(/Full name/i).fill("Dr. Sharma");
      await contactDialog.getByLabel(/Phone number/i).fill("+919800000222");
      await contactDialog.getByLabel(/Aliases \/ nicknames/i).fill("sharma");
      await contactDialog.getByLabel(/Pronunciation hint/i).fill("Doc-tor Shar-ma");
      await contactDialog.getByRole("button", { name: "Save" }).click();
      await expect(page.getByRole("heading", { name: "Dr. Sharma" })).toBeVisible();
      await expect(page.getByText(/Doc-tor Shar-ma/)).toBeVisible();

      // 10. Data Portability JSON & CSV export + JSON import preview/apply
      await page.getByRole("link", { name: /Accessibility & settings/i }).click();
      await expect(
        page.getByRole("heading", { level: 1, name: "ACCESSIBILITY & SETTINGS" }),
      ).toBeVisible();

      const [jsonDownload] = await Promise.all([
        page.waitForEvent("download"),
        page.getByRole("button", { name: "Export full JSON bundle" }).click(),
      ]);
      expect(jsonDownload.suggestedFilename()).toBe("autocore-export.json");
      const jsonExportPath = path.join(testInfo.outputDir, "autocore-export.json");
      await jsonDownload.saveAs(jsonExportPath);
      const exportedText = fs.readFileSync(jsonExportPath, "utf-8");
      const exportedJson = JSON.parse(exportedText) as {
        schema_version: string;
        contacts: Array<{ name: string; pronunciation_hint?: string | null }>;
        templates: Array<{ name: string }>;
      };
      expect(exportedJson.schema_version).toBe("1.0");
      expect(exportedJson.contacts.some((c) => c.name === "Dr. Sharma")).toBe(true);
      expect(exportedJson.templates.some((t) => t.name === "Afternoon Dentist")).toBe(true);
      expect(exportedText).not.toContain("demo_access_token");

      const [csvDownload] = await Promise.all([
        page.waitForEvent("download"),
        page.getByRole("button", { name: "Contacts" }).click(),
      ]);
      expect(csvDownload.suggestedFilename()).toContain("contacts");
      const csvExportPath = path.join(testInfo.outputDir, "autocore-contacts.csv");
      await csvDownload.saveAs(csvExportPath);
      const csvText = fs.readFileSync(csvExportPath, "utf-8");
      expect(csvText).toContain("Dr. Sharma");
      expect(csvText).toContain("Doc-tor Shar-ma");

      // Import preview + duplicate detection + confirmed apply
      await page.getByLabel("Import JSON backup").setInputFiles(jsonExportPath);
      await page.getByRole("button", { name: "Preview import" }).click();
      await expect(page.getByText(/Ready to import:/i)).toBeVisible();
      await expect(page.getByText(/Contacts: 1 matching existing record/i)).toBeVisible();
      await page.getByRole("button", { name: "Apply import" }).click();
      const importConfirmDialog = page.getByRole("dialog", { name: "Apply import" });
      await expect(importConfirmDialog).toBeVisible();
      await importConfirmDialog.getByRole("button", { name: "Confirm" }).click();
      await expect(page.getByText("Import completed successfully.")).toBeVisible();
      await runAxeAudit(page, "Settings Data Portability (1440x900)");

      // 11. 320px narrow reflow check in both English and Hindi
      await page.setViewportSize({ width: 320, height: 720 });
      for (const routeHash of ["#/home", "#/settings", "#/calendar", "#/tasks", "#/contacts"]) {
        await page.goto(`/${routeHash}`);
        await page.waitForTimeout(150);
        await assertNoHorizontalOverflow(page, `en-${routeHash}-320x720`);
      }

      await page.getByRole("button", { name: /हिं \(हिंदी\)/ }).click();
      await expect(page.locator("html")).toHaveAttribute("lang", "hi");
      for (const routeHash of ["#/home", "#/settings", "#/calendar", "#/tasks", "#/contacts"]) {
        await page.goto(`/${routeHash}`);
        await page.waitForTimeout(150);
        await assertNoHorizontalOverflow(page, `hi-${routeHash}-320x720`);
      }

      // Verify Cache Storage still has zero /api/ or private entries after all interactions
      const finalCachedUrls = await page.evaluate(async () => {
        if (!("caches" in window)) return [];
        const urls: string[] = [];
        for (const key of await caches.keys()) {
          const cache = await caches.open(key);
          for (const req of await cache.keys()) {
            urls.push(req.url);
          }
        }
        return urls;
      });
      for (const cachedUrl of finalCachedUrls) {
        expect(new URL(cachedUrl).pathname.startsWith("/api/")).toBe(false);
      }

      expect(consoleErrors).toEqual([]);
      expect(pageErrors).toEqual([]);
      expect(unexpectedServerErrors).toEqual([]);
    } finally {
      await cleanupOpenModeData(request);
      await page.evaluate(() => window.localStorage.clear());
    }
  });

  test("Protected Demo Auth: unauthenticated PWA 200 vs API 401, non-dismissible modal, invalid token rejection, HttpOnly session unlock, reload persistence, sign out clears state, and Axe WCAG 2.2 AA", async ({
    page,
    request,
  }) => {
    const demoToken = process.env.PLAYWRIGHT_DEMO_TOKEN || "";
    const sessionRes = await request.get("/api/v1/auth/session");
    expect(sessionRes.ok()).toBe(true);
    const session = (await sessionRes.json()) as { auth_required: boolean };
    test.skip(
      !session.auth_required || !demoToken,
      "Protected Demo Auth E2E runs only when AUTOCORE_DEMO_ACCESS_TOKEN and PLAYWRIGHT_DEMO_TOKEN are configured.",
    );

    // Unauthenticated visit: PWA shell assets return 200 while private API endpoints return 401
    for (const pwaPath of ["/manifest.webmanifest", "/sw.js", "/icons/icon-192.png"]) {
      const pwaRes = await request.get(pwaPath);
      expect(pwaRes.status(), `Expected 200 for ${pwaPath} in protected mode`).toBe(200);
    }
    for (const apiPath of ["/api/v1/contacts", "/api/v1/tasks", "/api/v1/plans"]) {
      const apiRes = await request.get(apiPath);
      expect(apiRes.status(), `Expected 401 for unauthenticated ${apiPath}`).toBe(401);
    }

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/home");

    const authDialog = page.getByRole("dialog", { name: "Demo access required" });
    await expect(authDialog).toBeVisible();
    await runAxeAudit(page, "Protected Demo Auth Modal (1440x900)");

    // Non-dismissible on Escape
    await page.keyboard.press("Escape");
    await expect(authDialog).toBeVisible();

    // Invalid token rejected cleanly
    await authDialog.getByLabel("Demo access token").fill("wrong-demo-token");
    await authDialog.getByRole("button", { name: "Unlock AutoCore" }).click();
    await expect(authDialog.getByText("Could not unlock demo access")).toBeVisible();

    // Valid token unlocks session via HttpOnly cookie without storing secret in localStorage or URL
    await authDialog.getByLabel("Demo access token").fill(demoToken);
    await authDialog.getByRole("button", { name: "Unlock AutoCore" }).click();
    await expect(authDialog).toHaveCount(0);
    await expect(
      page.getByRole("heading", { level: 1, name: "YOUR VOICE. YOUR CONTROL." }),
    ).toBeVisible();
    expect(page.url()).not.toContain(demoToken);

    const localStorageDump = await page.evaluate(() => JSON.stringify(window.localStorage));
    expect(localStorageDump).not.toContain(demoToken);

    // Create in-memory plan before sign out, then verify sign out locks browser and clears sensitive state
    await page.getByLabel("Your instruction").fill("Add task verify protected signout cleanup");
    await page.getByRole("button", { name: /Review my plan/i }).click();
    await expect(page.getByRole("button", { name: /Approve all pending/i })).toBeVisible();

    // Reload preserves HttpOnly session cookie
    await page.reload();
    await expect(page.getByRole("dialog", { name: "Demo access required" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();

    // Create another in-memory plan and sign out -> locks browser & clears in-memory plan/draft
    await page.getByLabel("Your instruction").fill("Add task verify signout reset");
    await page.getByRole("button", { name: /Review my plan/i }).click();
    await expect(page.getByRole("button", { name: /Approve all pending/i })).toBeVisible();

    await page.getByRole("button", { name: "Sign out" }).click();
    const relockDialog = page.getByRole("dialog", { name: "Demo access required" });
    await expect(relockDialog).toBeVisible();

    // Unlock again and confirm previous in-memory plan/draft was cleared
    await relockDialog.getByLabel("Demo access token").fill(demoToken);
    await relockDialog.getByRole("button", { name: "Unlock AutoCore" }).click();
    await expect(relockDialog).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Approve all pending/i })).toHaveCount(0);
    await expect(page.getByLabel("Your instruction")).toHaveValue("");

    // Verify Cache Storage has zero /api/ entries
    const cachedUrls = await page.evaluate(async () => {
      if (!("caches" in window)) return [];
      const urls: string[] = [];
      for (const key of await caches.keys()) {
        const cache = await caches.open(key);
        for (const req of await cache.keys()) {
          urls.push(req.url);
        }
      }
      return urls;
    });
    for (const cachedUrl of cachedUrls) {
      expect(new URL(cachedUrl).pathname.startsWith("/api/")).toBe(false);
    }

    // Clean up test history in protected mode
    await request.delete("/api/v1/history", {
      headers: { Authorization: `Bearer ${demoToken}` },
    });
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("dialog", { name: "Demo access required" })).toBeVisible();
  });
});
