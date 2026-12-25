/**
 * The stand behind the fan page: rows of phones, one of them yours. Joining lights your seat and a
 * single wave spreads from it. Purely decorative: it reads `data-phase` from the body, never
 * touches the player, and draws nothing once the show is starting.
 */

const WAVE_MS = 1600;
const canvas = document.getElementById("stand");
const calm = matchMedia("(prefers-reduced-motion: reduce)");
let seats = [];
let you = null;
let frame = null;
let waveStart = null;

/** A repeatable pseudo-random number in 0..1, so a resize never reshuffles the crowd. */
function chance(row, column) {
  const value = Math.sin(row * 127.1 + column * 311.7) * 43758.5453;
  return value - Math.floor(value);
}

/** Lay the curved rows out for the current viewport; the nearest rows are larger. */
function layout() {
  const scale = Math.min(devicePixelRatio || 1, 2);
  const width = innerWidth;
  const height = innerHeight;
  canvas.width = width * scale;
  canvas.height = height * scale;
  canvas.getContext("2d").setTransform(scale, 0, 0, scale, 0, 0);
  seats = [];
  you = null;
  // The stand fills the gap the page leaves between the text and the button.
  const top = document.querySelector(".foot").getBoundingClientRect().top + scrollY + 40;
  const depth = document.getElementById("join").getBoundingClientRect().top + scrollY - 24 - top;
  if (depth < 90) return; // No room (a phone held sideways): plain background.
  const rows = Math.min(15, Math.round(depth / 14));
  for (let row = 0; row < rows; row += 1) {
    const near = row / (rows - 1);
    const gap = 11 + near * 13;
    const half = Math.ceil(width / 2 / gap) + 1;
    for (let column = -half; column <= half; column += 1) {
      if (Math.abs(column) % 9 === 6) continue; // the aisles
      const x = width / 2 + column * gap;
      const bend = ((x - width / 2) / Math.max(width, 480)) ** 2 * 150;
      const seat = { x, y: top + depth * near ** 1.25 - bend, r: gap * 0.2, luck: chance(row, column) };
      if (row === Math.floor(rows * 0.65) && column === 0) you = seat;
      seats.push(seat);
    }
  }
}

/** Paint every seat; `reach` is how far the wave has travelled from your seat, in pixels. */
function paint(reach) {
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, innerWidth, innerHeight);
  if (you === null) return;
  for (const seat of seats) {
    const joined = Math.hypot(seat.x - you.x, seat.y - you.y) <= reach;
    const lit = seat === you ? reach > 0 : seat.luck < (joined ? 0.72 : 0.1);
    context.fillStyle = lit ? "#fff1c2" : "#2c469f";
    context.beginPath();
    context.arc(seat.x, seat.y, seat.r * (lit ? 1.15 : 1), 0, Math.PI * 2);
    context.fill();
  }
  context.strokeStyle = "#fff1c2";
  context.lineWidth = 2;
  context.beginPath();
  context.arc(you.x, you.y, you.r * 2.4, 0, Math.PI * 2);
  context.stroke();
}

/** Draw the current phase: the wave runs once, after that the picture stands still. */
function draw() {
  if (frame !== null) cancelAnimationFrame(frame);
  frame = null;
  const phase = document.body.dataset.phase;
  if (phase === "starting" || phase === "running") return;
  if (phase === "join") {
    paint(0);
    return;
  }
  waveStart ??= performance.now();
  const progress = calm.matches ? 1 : Math.min(1, (performance.now() - waveStart) / WAVE_MS);
  paint(1 + progress ** 1.6 * Math.hypot(innerWidth, innerHeight));
  if (progress < 1) frame = requestAnimationFrame(draw);
}

if (canvas instanceof HTMLCanvasElement) {
  layout();
  draw();
  addEventListener("resize", () => {
    // Joining hides the button the stand is measured from: keep the seats, redraw nothing.
    if (document.body.dataset.phase !== "join") return;
    layout();
    draw();
  });
  new MutationObserver(draw).observe(document.body, { attributeFilter: ["data-phase"] });
}
