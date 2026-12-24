// Every public probe drawn as one dot, grouped into blocks by country.
const SMALL = 90;

function split(items, x, y, w, h, out) {
  if (items.length === 1) { out.push({ ...items[0], x, y, w, h }); return; }
  const total = items.reduce((sum, item) => sum + item.probes, 0);
  let acc = 0, i = 0;
  while (i < items.length - 1 && acc + items[i].probes / 2 < total / 2) acc += items[i++].probes;
  i = Math.max(1, i);
  const share = items.slice(0, i).reduce((sum, item) => sum + item.probes, 0) / total;
  if (w >= h) {
    split(items.slice(0, i), x, y, w * share, h, out);
    split(items.slice(i), x + w * share, y, w * (1 - share), h, out);
  } else {
    split(items.slice(0, i), x, y, w, h * share, out);
    split(items.slice(i), x, y + h * share, w, h * (1 - share), out);
  }
}

export function drawCensus(canvas, countries, onPick) {
  const big = countries.filter((c) => c.probes >= SMALL);
  const rest = countries.filter((c) => c.probes < SMALL);
  const items = big.map((c) => ({ code: c.code, probes: c.probes }));
  const restTotal = rest.reduce((sum, c) => sum + c.probes, 0);
  if (restTotal) items.push({ code: rest.length + " others", probes: restTotal, rest: true });
  items.sort((a, b) => b.probes - a.probes);
  if (!items.length) return;
  let blocks = [];

  function paint() {
    const width = canvas.clientWidth, height = canvas.clientHeight, ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio; canvas.height = height * ratio;
    const ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    blocks = []; split(items, 0, 0, width, height, blocks);
    for (const b of blocks) {
      const w = b.w - 5, h = b.h - 5;
      if (w <= 0 || h <= 0) continue;
      const labelled = w > 30 && h > 30;
      const top = b.y + (labelled ? 18 : 0), area = h - (labelled ? 18 : 0);
      const pitch = Math.sqrt((w * area) / b.probes);
      const cols = Math.max(1, Math.floor(w / pitch));
      const stepY = area / Math.ceil(b.probes / cols);
      const r = Math.max(0.6, Math.min(pitch, stepY) * 0.36);
      ctx.fillStyle = b.rest ? "#7fe0ff" : "#ffc233";
      for (let n = 0; n < b.probes; n++) {
        ctx.beginPath();
        ctx.arc(b.x + (n % cols + 0.5) * (w / cols), top + (Math.floor(n / cols) + 0.5) * stepY, r, 0, 7);
        ctx.fill();
      }
      if (labelled) {
        ctx.fillStyle = "#fff"; ctx.font = "600 12px Archivo, sans-serif";
        ctx.fillText(b.code, b.x, b.y + 12, w);
      }
    }
  }
  const at = (event) => {
    const box = canvas.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top;
    return blocks.find((b) => x >= b.x && x < b.x + b.w && y >= b.y && y < b.y + b.h);
  };
  canvas.addEventListener("mousemove", (event) => {
    const b = at(event);
    canvas.title = b ? b.code + ": " + b.probes.toLocaleString() + " probes" : "";
    canvas.style.cursor = b && !b.rest ? "pointer" : "default";
  });
  canvas.addEventListener("click", (event) => { const b = at(event); if (b && !b.rest) onPick(b.code); });
  new ResizeObserver(paint).observe(canvas);
}