import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const ROUTES = [
  {
    hash: "#/home",
    enTitle: "Home",
    hiTitle: "होम",
    enDesc: "Voice-first command workspace",
    hiDesc: "आवाज़-आधारित निर्देश कार्यक्षेत्र",
  },
  {
    hash: "#/history",
    enTitle: "History",
    hiTitle: "इतिहास",
    enDesc: "Recent plans and execution records",
    hiDesc: "हाल की योजनाएं और निष्पादन रिकॉर्ड",
  },
  {
    hash: "#/contacts",
    enTitle: "Contacts",
    hiTitle: "संपर्क",
    enDesc: "Manage recipients for messages and emails",
    hiDesc: "संदेश और ईमेल प्राप्तकर्ताओं को प्रबंधित करें",
  },
  {
    hash: "#/calendar",
    enTitle: "Calendar",
    hiTitle: "कैलेंडर",
    enDesc: "Local agenda and iCalendar exports",
    hiDesc: "स्थानीय समय-सारणी और iCalendar निर्यात",
  },
  {
    hash: "#/tasks",
    enTitle: "Tasks",
    hiTitle: "कार्य",
    enDesc: "Pending and completed tasks",
    hiDesc: "लंबित और पूर्ण कार्य",
  },
  {
    hash: "#/reminders",
    enTitle: "Reminders",
    hiTitle: "रिमाइंडर",
    enDesc: "Due and upcoming reminders",
    hiDesc: "देय और आगामी रिमाइंडर",
  },
  {
    hash: "#/settings",
    enTitle: "Accessibility & settings",
    hiTitle: "सुलभता और सेटिंग्स",
    enDesc: "Language, guided mode, text size, and data controls",
    hiDesc: "भाषा, मार्गदर्शित मोड, अक्षर आकार और डेटा नियंत्रण",
  },
] as const;

const REMOVED_STATUS_BADGE_LABELS = [
  "Demo access locked",
  "Checking backend…",
  "Typing & dictation ready",
  "Interpreter unavailable",
  "डेमो प्रवेश लॉक है",
  "बैकएंड की जांच हो रही है…",
  "टाइपिंग और डिक्टेशन तैयार हैं",
  "इंटरप्रेटर उपलब्ध नहीं है",
];

async function runAxeAudit(page: Page, contextName: string) {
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
      if (rect.width > 0 && rect.right > innerWidth + 1) {
        offenders.push(
          `${el.tagName}.${String(el.className).slice(0, 40)} right=${Math.round(rect.right)}`,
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

test.describe("UI Shell Fixes: Sticky Sidebar, Utility Header Cleanup & Accessibility", () => {
  test("desktop rail stays sticky while scrolling, supports independent vertical overflow, and keeps Settings pinned at bottom", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/home");
    await expect(page.getByRole("heading", { level: 1, name: "YOUR VOICE. YOUR CONTROL." })).toBeVisible();

    const initialMetrics = await page.evaluate(() => {
      const htmlStyle = getComputedStyle(document.documentElement);
      const bodyStyle = getComputedStyle(document.body);
      const rail = document.querySelector("aside");
      if (!rail) throw new Error("Desktop rail <aside> not found");
      const railStyle = getComputedStyle(rail);
      const railRect = rail.getBoundingClientRect();
      const settingsLink = rail.querySelector('a[href="#/settings"]');
      const settingsRect = settingsLink?.getBoundingClientRect() ?? null;
      return {
        htmlOverflowX: htmlStyle.overflowX,
        bodyOverflowX: bodyStyle.overflowX,
        railPosition: railStyle.position,
        railTop: railStyle.top,
        railAlignSelf: railStyle.alignSelf,
        railOverflowY: railStyle.overflowY,
        railRectTop: railRect.top,
        railRectHeight: railRect.height,
        innerHeight: window.innerHeight,
        docScrollHeight: document.documentElement.scrollHeight,
        settingsBottom: settingsRect?.bottom ?? 0,
        settingsTop: settingsRect?.top ?? 0,
      };
    });

    expect(initialMetrics.htmlOverflowX).toBe("clip");
    expect(initialMetrics.bodyOverflowX).toBe("clip");
    expect(initialMetrics.railPosition).toBe("sticky");
    expect(initialMetrics.railTop).toBe("0px");
    expect(["flex-start", "flow-start"]).toContain(initialMetrics.railAlignSelf);
    expect(initialMetrics.railOverflowY).toBe("auto");
    expect(initialMetrics.railRectTop).toBe(0);
    expect(initialMetrics.railRectHeight).toBe(900);
    expect(initialMetrics.settingsTop).toBeGreaterThan(600);
    expect(initialMetrics.settingsBottom).toBeLessThanOrEqual(900);
    expect(initialMetrics.docScrollHeight).toBeGreaterThan(950);

    // Scroll page down and confirm rail remains pinned to top: 0
    await page.evaluate(() => window.scrollTo(0, 600));
    await page.waitForTimeout(100);

    const scrolledMetrics = await page.evaluate(() => {
      const rail = document.querySelector("aside")!;
      const railRect = rail.getBoundingClientRect();
      const settingsLink = rail.querySelector('a[href="#/settings"]')!;
      const settingsRect = settingsLink.getBoundingClientRect();
      return {
        scrollY: window.scrollY,
        railRectTop: railRect.top,
        railRectBottom: railRect.bottom,
        settingsTop: settingsRect.top,
        settingsBottom: settingsRect.bottom,
      };
    });

    expect(scrolledMetrics.scrollY).toBeGreaterThan(300);
    expect(Math.round(scrolledMetrics.railRectTop)).toBe(0);
    expect(Math.round(scrolledMetrics.railRectBottom)).toBe(900);
    expect(scrolledMetrics.settingsTop).toBeGreaterThan(600);
    expect(scrolledMetrics.settingsBottom).toBeLessThanOrEqual(900);

    // Clicking Settings from scrolled state works immediately
    await page.locator('aside a[href="#/settings"]').click();
    await expect(
      page.getByRole("heading", { level: 1, name: "ACCESSIBILITY & SETTINGS" }),
    ).toBeVisible();

    // Short desktop viewport (1280x480): rail scrolls independently so Settings remains reachable while sticky
    await page.setViewportSize({ width: 1280, height: 480 });
    await page.goto("/#/home");
    await page.evaluate(() => window.scrollTo(0, 400));
    await page.waitForTimeout(100);

    const shortRailMetrics = await page.evaluate(() => {
      const rail = document.querySelector("aside")!;
      const railRect = rail.getBoundingClientRect();
      return {
        scrollY: window.scrollY,
        railRectTop: railRect.top,
        railRectHeight: railRect.height,
        railScrollHeight: rail.scrollHeight,
        railClientHeight: rail.clientHeight,
      };
    });

    expect(shortRailMetrics.scrollY).toBeGreaterThan(200);
    expect(Math.round(shortRailMetrics.railRectTop)).toBe(0);
    expect(shortRailMetrics.railRectHeight).toBe(480);
    expect(shortRailMetrics.railScrollHeight).toBeGreaterThan(shortRailMetrics.railClientHeight);

    const settingsInShortRail = page.locator('aside a[href="#/settings"]');
    await settingsInShortRail.scrollIntoViewIfNeeded();
    const settingsBox = await settingsInShortRail.boundingBox();
    expect(settingsBox).not.toBeNull();
    expect(settingsBox!.y + settingsBox!.height).toBeLessThanOrEqual(480);
  });

  test("utility header keeps titles and controls without subtitles or backend status badges across all 7 routes, EN/HI, mobile drawer, keyboard navigation, and WCAG 2.2 AA", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/home");
    await expect(page.getByRole("heading", { level: 1, name: "YOUR VOICE. YOUR CONTROL." })).toBeVisible();

    // Verify redundant technical model details strip is omitted when healthy
    await expect(page.getByRole("button", { name: /Review my plan/i })).toBeEnabled();
    await expect(page.getByText(/Technical model details/i)).toHaveCount(0);

    // Verify language selector & Guided mode controls are present in utility header
    await expect(page.getByRole("button", { name: "EN (English)" })).toBeVisible();
    await expect(page.getByRole("button", { name: /हिं \(हिंदी\)/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Guided mode$/i })).toBeVisible();

    // Check all 7 routes in EN (1440x900)
    const utilityHeader = page.locator('[class*="utilityHeader"]');
    for (const r of ROUTES) {
      await page.goto(`/${r.hash}`);
      await page.waitForTimeout(100);
      await expect(utilityHeader.locator('[class*="utilityTitle"]')).toHaveText(r.enTitle);
      await expect(utilityHeader.locator('[class*="utilitySubtitle"]')).toHaveCount(0);
      await expect(utilityHeader.getByText(r.enDesc, { exact: true })).toHaveCount(0);
      for (const badgeLabel of REMOVED_STATUS_BADGE_LABELS) {
        await expect(utilityHeader.getByText(badgeLabel, { exact: true })).toHaveCount(0);
      }
      await assertNoHorizontalOverflow(page, `desktop-en-${r.hash}-1440`);
      await runAxeAudit(page, `Desktop EN ${r.hash}`);
    }

    // Switch to Hindi and check all 7 routes (1440x900)
    await page.getByRole("button", { name: /हिं \(हिंदी\)/ }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "hi");
    for (const r of ROUTES) {
      await page.goto(`/${r.hash}`);
      await page.waitForTimeout(100);
      await expect(utilityHeader.locator('[class*="utilityTitle"]')).toHaveText(r.hiTitle);
      await expect(utilityHeader.locator('[class*="utilitySubtitle"]')).toHaveCount(0);
      await expect(utilityHeader.getByText(r.hiDesc, { exact: true })).toHaveCount(0);
      for (const badgeLabel of REMOVED_STATUS_BADGE_LABELS) {
        await expect(utilityHeader.getByText(badgeLabel, { exact: true })).toHaveCount(0);
      }
      await assertNoHorizontalOverflow(page, `desktop-hi-${r.hash}-1440`);
    }

    // Switch back to English and verify keyboard navigation (Skip to content + rail + header controls)
    await page.getByRole("button", { name: "EN (English)" }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await page.goto("/#/contacts");
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: "CONTACTS" })).toBeVisible();
    await page.keyboard.press("Tab");
    const skipLink = page.getByRole("link", { name: /Skip to main content/i });
    await expect(skipLink).toBeFocused();
    await page.keyboard.press("Enter");
    expect(await page.evaluate(() => document.activeElement?.id)).toBe("main-content");

    // Verify Tab reaches rail links and utility header controls
    const homeNavLink = page.locator("aside").getByRole("link", { name: "Home" });
    await homeNavLink.focus();
    await expect(homeNavLink).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.locator("aside").getByRole("link", { name: "History" })).toBeFocused();

    // 1280x720 check
    await page.setViewportSize({ width: 1280, height: 720 });
    for (const r of ROUTES) {
      await page.goto(`/${r.hash}`);
      await page.waitForTimeout(100);
      await assertNoHorizontalOverflow(page, `desktop-en-${r.hash}-1280`);
    }

    // Mobile & tablet drawer below 1024px (768x1024, 390x844, 320x720)
    for (const vp of [
      { width: 768, height: 1024 },
      { width: 390, height: 844 },
      { width: 320, height: 720 },
    ]) {
      await page.setViewportSize(vp);
      await page.goto("/#/home");
      await expect(page.locator("aside")).toBeHidden();
      const menuBtn = page.getByRole("button", { name: /Menu/i });
      await expect(menuBtn).toBeVisible();

      await menuBtn.click();
      const drawer = page.getByRole("dialog", { name: /Navigation menu/i });
      await expect(drawer).toBeVisible();
      await runAxeAudit(page, `Mobile Drawer (${vp.width}x${vp.height})`);

      // Escape closes drawer cleanly
      await page.keyboard.press("Escape");
      await expect(drawer).toHaveCount(0);
      await expect(menuBtn).toBeVisible();

      // Re-open drawer and navigate to Tasks via keyboard/click
      await menuBtn.click();
      await drawer.getByRole("link", { name: "Tasks" }).click();
      await expect(drawer).toHaveCount(0);
      await expect(page.getByRole("heading", { level: 1, name: "TASKS" })).toBeVisible();

      for (const r of ROUTES) {
        await page.goto(`/${r.hash}`);
        await page.waitForTimeout(100);
        await assertNoHorizontalOverflow(page, `mobile-${vp.width}x${vp.height}-${r.hash}`);
      }
    }
  });
});
