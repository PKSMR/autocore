const { chromium } = require('D:/AUTOCORE/frontend/node_modules/playwright');
const fs = require('node:fs');
const path = require('node:path');

const DECK_HTML = path.resolve('D:/AUTOCORE/pitch_deck/deck.html');
const OUT_PDF = path.resolve('D:/AUTOCORE/AutoCore_Round2_Pitch_Deck.pdf');
const PREVIEW_DIR = 'C:/Users/2rpar/.gemini/antigravity/brain/8d4bf4ff-582f-46c4-b84f-3b6c9beb0049/scratch/deck_pages';

fs.mkdirSync(PREVIEW_DIR, { recursive: true });

(async () => {
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 2 });
  const page = await context.newPage();

  await page.goto(`file:///${DECK_HTML.replace(/\\/g, '/')}`, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(400);

  // Check overflow on every slide
  const layoutAudit = await page.evaluate(() => {
    const slides = Array.from(document.querySelectorAll('.slide'));
    return slides.map((s, idx) => ({
      page: idx + 1,
      scrollWidth: s.scrollWidth,
      clientWidth: s.clientWidth,
      scrollHeight: s.scrollHeight,
      clientHeight: s.clientHeight,
      overflowX: s.scrollWidth > s.clientWidth + 1,
      overflowY: s.scrollHeight > s.clientHeight + 1,
    }));
  });

  const overflows = layoutAudit.filter(x => x.overflowX || x.overflowY);
  console.log('SLIDE_COUNT:', layoutAudit.length);
  console.log('OVERFLOW_ISSUES:', JSON.stringify(overflows));

  // Capture PNG preview of every single slide for visual inspection
  const slideLocators = page.locator('.slide');
  const count = await slideLocators.count();
  for (let i = 0; i < count; i++) {
    const num = String(i + 1).padStart(2, '0');
    await slideLocators.nth(i).screenshot({ path: path.join(PREVIEW_DIR, `page_${num}.png`) });
  }

  // Export vector PDF with selectable text and embedded fonts
  await page.pdf({
    path: OUT_PDF,
    width: '13.333in',
    height: '7.5in',
    printBackground: true,
    preferCSSPageSize: true,
    margin: { top: '0in', right: '0in', bottom: '0in', left: '0in' },
  });

  const stats = fs.statSync(OUT_PDF);
  console.log('PDF_PATH:', OUT_PDF);
  console.log('PDF_BYTES:', stats.size, `(${(stats.size / (1024 * 1024)).toFixed(2)} MB)`);

  await browser.close();
})();
