#!/usr/bin/env node
// Render docs/promo/animation.html frame by frame, then encode the demo video,
// the README GIF and the preview card with ffmpeg.
//
//   node scripts/render-promo.js [out-dir]          everything (default: docs/media, preview.png at the root)
//   node scripts/render-promo.js out --stills 2,6   PNG stills at those seconds
//
// Needs Playwright with Chromium, ffmpeg, and the Inter and JetBrains Mono fonts.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const root = path.resolve(__dirname, '..');
const args = process.argv.slice(2);
const custom = args[0] && !args[0].startsWith('--');
const out = path.resolve(custom ? args[0] : path.join(root, 'docs/media'));
const previewPath = custom ? path.join(out, 'preview.png') : path.join(root, 'preview.png');
const stillsArg = args.indexOf('--stills');
const FPS = 30;

async function main() {
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
  await page.goto('file://' + path.join(root, 'docs/promo/animation.html') + '?manual');
  await page.waitForFunction(() => window.renderReady);
  const duration = await page.evaluate(() => DURATION);

  if (stillsArg >= 0) {
    for (const t of args[stillsArg + 1].split(',').map(Number)) {
      await page.evaluate(t => render(t), t);
      await page.screenshot({ path: path.join(out, `still-${t}.png`) });
    }
    await browser.close();
    return;
  }

  const frames = fs.mkdtempSync(path.join(os.tmpdir(), 'edge-strip-frames-'));
  const count = Math.round(duration * FPS);
  for (let i = 0; i < count; i++) {
    await page.evaluate(t => render(t), i / FPS);
    await page.screenshot({ path: path.join(frames, `f${String(i).padStart(4, '0')}.jpg`), type: 'jpeg', quality: 92 });
  }
  // The preview card shows the desktop with the strip in place.
  await page.evaluate(() => render(8.6));
  await page.evaluate(() => { for (const id of ['panel', 'cursor', 'ring', 'wheel', 'caption', 'fade']) document.getElementById(id).style.display = 'none'; });
  await page.screenshot({ path: path.join(frames, 'desktop.png') });
  const card = await browser.newPage({ viewport: { width: 1672, height: 941 } });
  await card.goto('file://' + path.join(root, 'docs/promo/card.html') + '?shot=' + encodeURIComponent('file://' + path.join(frames, 'desktop.png')));
  await card.waitForFunction(() => window.cardReady);
  await card.screenshot({ path: previewPath });
  await browser.close();

  const input = ['-y', '-v', 'error', '-framerate', String(FPS), '-i', path.join(frames, 'f%04d.jpg')];
  execFileSync('ffmpeg', [...input, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '20', '-preset', 'slow',
    '-movflags', '+faststart', path.join(out, 'edge-strip-how-to.mp4')]);
  execFileSync('ffmpeg', [...input, '-vf',
    'fps=15,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle',
    '-loop', '0', path.join(out, 'edge-strip-demo.gif')]);
  fs.rmSync(frames, { recursive: true, force: true });
}

main().catch(e => { console.error(e); process.exit(1); });
