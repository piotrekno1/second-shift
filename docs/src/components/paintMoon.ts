// Paths traced against the 1008 × 1008 night-shift illustration. Keep its
// silhouette fixed and pivot the two gloves independently around the cuffs.
const gloves = [
  {
    wrist: [415, 630],
    outline: new Path2D('M253 692 L260 632 Q271 614 295 612 Q315 594 350 598 C381 575 450 616 437 664 L428 676 L426 686 Q404 701 389 733 Q356 738 354 704 Q349 700 345 712 L336 739 Q325 758 301 749 Q285 741 290 701 Q271 711 262 693 Z'),
    finger: new Path2D('M290 702 Q295 663 327 658 L352 682 Q338 701 336 730 Q332 758 303 750 Q287 745 290 702Z'),
    key: new Path2D('M300 760 L309 753 L334 760 L334 770 Z'),
    taps: [0.26, 0.74, 1.31, 1.84, 2.39, 3.87, 4.38, 4.95, 5.61, 6.38, 6.91, 8.26, 8.78, 9.43, 10.77, 11.28, 11.93],
  },
  {
    wrist: [614, 701],
    outline: new Path2D('M380 760 Q390 713 427 686 Q454 669 477 684 Q499 666 528 667 C566 618 650 671 634 734 Q628 773 584 776 Q560 788 541 778 L526 806 Q511 829 489 808 L485 794 Q471 826 446 804 Q440 798 444 771 L432 783 Q419 792 402 778 Q378 785 380 760 Z'),
    finger: new Path2D('M485 794 Q491 751 537 739 L558 757 Q536 767 526 806 Q511 829 489 808 Z'),
    key: new Path2D('M466 822 L481 810 L532 822 L517 835 Z'),
    taps: [0.46, 0.98, 1.56, 2.12, 3.54, 4.14, 4.6, 5.25, 6.1, 6.64, 7.17, 8.56, 9.12, 10.51, 11.02, 11.55, 12.21],
  },
];
const eyes = [
  {
    outline: new Path2D('M474 273 Q486 226 511 253 C541 279 566 381 520 409 L511 412 Q494 399 486 382 L479 365 Q461 323 474 273Z'),
    pupil: new Path2D('M482 313 L528 313 L528 381 L482 381Z'),
    x: 509, y: 368, slope: 7, height: 135, radius: 36,
  },
  {
    outline: new Path2D('M591 408 C532 389 535 251 599 213 C662 176 693 289 635 375 Q614 386 591 408Z'),
    pupil: new Path2D('M562 305 L608 305 L608 369 L562 369Z'),
    x: 604, y: 361, slope: -12, height: 162, radius: 56,
  },
];
const steam = new Path2D('M721 815 Q726 796 751 793 C810 777 719 746 819 720 Q863 708 846 680 Q905 689 874 742 L854 751 Q880 816 799 820 L774 815 Z');

function ease(value: number) {
  const x = Math.max(0, Math.min(1, value));
  return x * x * (3 - 2 * x);
}

export function paintMoon(ctx: CanvasRenderingContext2D, image: HTMLImageElement, seconds: number) {
  const t = seconds % 13;
  const phase = t * Math.PI * 2 / 13;
  // The original 1254px square starts 200px into the completed WebP.
  // Map the whole image into the same units as the traced paths.
  const unit = 1008 / 1254;
  const left = 200 * unit;
  const width = 1454 * unit;
  const height = 1354 * unit;
  const scaleX = ctx.canvas.width / width;
  ctx.resetTransform();
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  ctx.setTransform(scaleX, 0, 0, ctx.canvas.height / height, left * scaleX, 0);
  const draw = () => ctx.drawImage(image, -left, 0, width, height);
  draw();

  const activity = typeOnKeyboard(ctx, draw, t);
  animateEyes(ctx, draw, t);

  ctx.save();
  ctx.clip(steam);
  ctx.clearRect(700, 670, 200, 144);
  ctx.restore();
  ctx.save();
  ctx.translate(0, 814);
  ctx.transform(1, 0, .068 * Math.sin(phase * 5), 1, 0, 0);
  ctx.translate(0, -814);
  ctx.clip(steam);
  draw();
  ctx.restore();

  const light = ctx.createRadialGradient(122, 665, 0, 122, 665, 135);
  light.addColorStop(0, `rgba(238, 193, 255, ${.13 + .07 * Math.sin(phase * 4) + .1 * activity})`);
  light.addColorStop(1, 'rgba(238, 193, 255, 0)');
  ctx.globalCompositeOperation = 'source-atop';
  ctx.fillStyle = light;
  ctx.fillRect(0, 530, 257, 270);
  ctx.globalCompositeOperation = 'source-over';
}

function typeOnKeyboard(ctx: CanvasRenderingContext2D, draw: () => void, t: number) {
  let activity = 0;
  for (const { wrist, outline, finger, key, taps } of gloves) {
    const tap = taps.find(time => t >= time - .22 && t <= time + .11);
    if (tap === undefined) continue;
    const dt = t - tap;
    const lift = ease((dt + .22) / .14) * ease(-dt / .08);
    const press = ease((dt + .052) / .06) * ease((.11 - dt) / .1);
    activity += press;

    ctx.save();
    ctx.fillStyle = '#211b22';
    ctx.fill(outline);
    ctx.fill(key);
    ctx.translate(0, press * 3);
    ctx.fillStyle = '#f0dab2';
    ctx.fill(key);
    ctx.restore();

    const [x, y] = wrist;
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(.058 * lift - .014 * press);
    ctx.translate(-x, -y);
    ctx.save();
    ctx.clip(outline);
    draw();
    ctx.restore();
    // Only clear the fingertip. The top overlaps the palm as it pivots.
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, y + 89, 1008, 110);
    ctx.clip();
    ctx.fillStyle = '#251f24';
    ctx.fill(finger);
    ctx.restore();
    ctx.translate(0, 4 * press - 4 * lift);
    ctx.clip(finger);
    draw();
    ctx.restore();
  }
  return activity;
}

function animateEyes(ctx: CanvasRenderingContext2D, draw: () => void, t: number) {
  const blink = Math.max(...[2.84, 5.82, 7.69, 10.12, 12.64].map(time =>
    ease((t - time + .108) / .086) * ease((time + .152 - t) / .125)));
  const glance = ease((t - 2.82) / .15) * ease((3.47 - t) / .16);
  if (!blink && !glance) return;
  for (const { outline, pupil, x, y, slope, height, radius } of eyes) {
    ctx.save();
    ctx.clip(outline);
    if (glance) {
      ctx.save();
      ctx.clip(pupil);
      ctx.clearRect(450, 300, 220, 110);
      ctx.translate(0, -6 * glance);
      draw();
      ctx.restore();
    }
    if (blink) {
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(radius, 1);
      const top = -height * (1 - blink);
      const bottom = 78 * (1 - blink);
      ctx.beginPath();
      for (const [edge, outer] of [[top, -220], [bottom, 130]]) {
        ctx.moveTo(-1.3, outer);
        ctx.lineTo(-1.3, edge - 32 - slope * 1.3);
        ctx.quadraticCurveTo(0, edge + 32, 1.3, edge - 32 + slope * 1.3);
        ctx.lineTo(1.3, outer);
        ctx.closePath();
      }
      ctx.restore();
      ctx.fillStyle = '#fc9909';
      ctx.strokeStyle = '#633714';
      ctx.lineWidth = 8;
      ctx.fill();
      ctx.stroke();
      ctx.stroke(outline);
    }
    ctx.restore();
  }
}
