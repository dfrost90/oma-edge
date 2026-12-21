# Promo preview

`preview.png` (the card used by the repository and plugin listing) and the demo
in `docs/media/` are synthetic: the desktop, apps and panel are simplified
drawings, not a capture of a real session. They show the plugin's steps without
any real windows, accounts or personal data.

- [`animation.html`](animation.html) draws the scene. `render(t)` draws it at
  `t` seconds; open the page in a browser to watch it play.
- [`card.html`](card.html) lays out the preview card around one still of the
  animation.
- [`scripts/render-promo.js`](../../scripts/render-promo.js) steps through the
  animation frame by frame and writes `preview.png`,
  `docs/media/edge-strip-how-to.mp4` and `docs/media/edge-strip-demo.gif`.

To render again after changing the animation:

```bash
node scripts/render-promo.js            # writes preview.png and docs/media/
node scripts/render-promo.js /tmp/out --stills 4,8   # PNG stills to check a change
```

It needs Playwright with Chromium, ffmpeg, and the Inter and JetBrains Mono
fonts. The animation's captions and the panel labels should follow the real
panel when it changes.

The bar and panel icon is drawn directly in QML: one large work area beside two
stacked edge slots. It inherits the current theme and active-state color and
requires no icon font glyph or bitmap asset.
