import { fileURLToPath } from 'node:url';
import sharp from 'sharp';

const asset = name => fileURLToPath(new URL('../src/assets/' + name, import.meta.url));

// Keep the original square intact for the hand-traced animation. Both the
// static fallback and the canvas load the same, fully assembled silhouette.
await sharp(asset('night-shift.webp'))
  .extend({ left: 200, bottom: 100, background: '#00000000' })
  .composite([{ input: asset('monitor.svg') }])
  .webp({ lossless: true })
  .toFile(asset('night-shift-complete.webp'));
