// Optional check of examples/browser in a real headless browser, with a made-up microphone (tone bursts, no real audio).
//   1. python tests/mock_wire1.py 18765
//   2. SAIDWIRE_API_KEY=sk_test_mock.not_a_real_key SAIDWIRE_URL=ws://127.0.0.1:18765/v1/listen PORT=18080 python examples/browser/relay.py
//   3. PLAYWRIGHT=/path/to/node_modules/playwright node tests/browser_check.js http://localhost:18080
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');

(async () => {
  const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await page.addInitScript(() => {
    // A microphone that "says" three short tones, then stays quiet for 2 seconds, over and over.
    navigator.mediaDevices.getUserMedia = async () => {
      const ctx = new AudioContext();
      const osc = ctx.createOscillator(), gain = ctx.createGain(), out = ctx.createMediaStreamDestination();
      osc.frequency.value = 440; gain.gain.value = 0;
      for (let g = 0; g < 40; g++) for (let w = 0; w < 3; w++) {
        const t = ctx.currentTime + 0.5 + g * 3 + w * 0.3;
        gain.gain.setValueAtTime(0.5, t); gain.gain.setValueAtTime(0, t + 0.18);
      }
      osc.connect(gain).connect(out); osc.start();
      return out.stream;
    };
  });
  await page.goto(process.argv[2]);
  await page.click('#start');
  await page.waitForFunction(() => window.surveyRows && window.surveyRows.length === 3, null, { timeout: 60000 });
  const rows = await page.evaluate(() => window.surveyRows);
  const title = await page.textContent('#question');
  const link = await page.isVisible('#download');
  const tableRows = await page.locator('#answers tr').count();
  await browser.close();
  const checks = [
    [rows.every((r) => r.answer && r.answer.split(' ').length >= 1), '3 answers, none empty: ' + JSON.stringify(rows.map((r) => r.answer))],
    [title === 'Thank you' && link && tableRows === 3, 'thank-you screen, 3 table rows and the download link are shown'],
    [errors.length === 0, 'no page errors' + (errors.length ? ': ' + errors.join(' | ') : '')],
  ];
  let failed = 0;
  for (const [good, name] of checks) { console.log((good ? '  ok    ' : '  FAIL  ') + name); if (!good) failed++; }
  console.log(`\n${checks.length - failed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error('browser check could not run:', e.message); process.exit(2); });
