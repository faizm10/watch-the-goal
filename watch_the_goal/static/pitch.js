// Metres from top left. Leave a four-metre apron for goals and touchline labels.
const pitch = document.querySelector("#pitch"),
  ctx = pitch.getContext("2d");
const blue = "#65d2ff",
  red = "#ff806d",
  gold = "#ffdc79";
const scale = 12,
  left = 4.5,
  top = 4.5;
const ink = { home: blue, away: red };
const colour = (d, id) => (id === "ball" ? gold : ink[d.roster[id].team] || "#eee");
const entries = (f) => Object.entries(f.points).filter(([, p]) => p.x != null);
function line(c, x, y, a, b) {
  c.beginPath();
  c.moveTo(x, y);
  c.lineTo(a, b);
  c.stroke();
}
function circle(c, x, y, r, fill, stroke) {
  c.beginPath();
  c.arc(x, y, r, 0, Math.PI * 2);
  if (fill) {
    c.fillStyle = fill;
    c.fill();
  }
  if (stroke) {
    c.strokeStyle = stroke;
    c.stroke();
  }
}
function surface() {
  ctx.setTransform(scale, 0, 0, scale, scale * left, scale * top);
  ctx.fillStyle = "#0c493e";
  ctx.fillRect(-5, -5, 115, 78);
  for (let n = 0; n < 14; n++) {
    ctx.fillStyle = n % 2 ? "#116754" : "#126e59";
    ctx.fillRect(n * 7.5, 0, 7.5, 68);
  }
  ctx.strokeStyle = "#b9e7d5bb";
  ctx.lineWidth = 0.2;
  ctx.strokeRect(0, 0, 105, 68);
  line(ctx, 52.5, 0, 52.5, 68);
  circle(ctx, 52.5, 34, 9.15, null, ctx.strokeStyle);
  circle(ctx, 52.5, 34, 0.34, "#c6e9dd");
  for (const sign of [1, -1]) {
    ctx.save();
    if (sign < 0) {
      ctx.translate(105, 0);
      ctx.scale(-1, 1);
    }
    ctx.strokeRect(0, 13.84, 16.5, 40.32);
    ctx.strokeRect(0, 24.84, 5.5, 18.32);
    ctx.strokeRect(-2, 30.34, 2, 7.32);
    circle(ctx, 11, 34, 0.3, "#c6e9dd");
    ctx.beginPath();
    ctx.arc(11, 34, 9.15, -0.925, 0.925);
    ctx.stroke();
    for (const y of [0, 68]) {
      ctx.beginPath();
      ctx.arc(0, y, 1, y ? -Math.PI / 2 : 0, y ? 0 : Math.PI / 2);
      ctx.stroke();
    }
    ctx.restore();
  }
}
function marker(c, d, id, p, selected, r, focus = {}) {
  const { x, y } = p;
  c.save();
  c.lineWidth = r * 0.13;
  if (focus.dim && id !== selected && id !== "ball") c.globalAlpha = 0.25;
  if (selected === id) {
    circle(c, x, y, 1.5 * r, null, focus.active ? gold : "#fff");
    if (focus.active) circle(c, x, y, 1.8 * r, null, "#ffdc7970");
  }
  if (p.state === "interpolated") c.globalAlpha = 0.5;
  c.shadowBlur = 5;
  c.shadowColor = "#07192d88";
  c.shadowOffsetY = 3;
  circle(c, x, y, id === "ball" ? r * 0.65 : r, colour(d, id), id === "ball" ? "#1b2631" : "#fff");
  c.shadowBlur = 0;
  c.shadowOffsetY = 0;
  if (id !== "ball") {
    c.fillStyle = "#0c1a2e";
    const person = d.roster[id];
    const caption = person.number || (person.ocr ? person.ocr.value + "?" : d.source.model ? id : id.slice(1));
    c.font = "bold " + r * (caption.length > 2 ? 0.81 : 1.05) + "px Arial";
    c.textAlign = "center";
    c.textBaseline = "middle";
    c.fillText(caption, x, y + 0.05 * r, 1.85 * r);
  }
  c.restore();
}

let cache;
function staticLayer(d, mode, selected, index) {
  const key = [d.id, d.revision, mode, selected, mode === "player" ? index : 0].join("-");
  if (cache?.key !== key) {
    const canvas = document.createElement("canvas");
    canvas.width = 630;
    canvas.height = 408;
    const c = canvas.getContext("2d");
    c.scale(6, 6);
    if (mode === "passes") {
      const links = new Map();
      for (const e of d.events) {
        if (e.kind !== "pass" || e.status === "rejected" || !e.actor || !e.other) continue;
        const k = [e.actor, e.other].sort().join("-");
        links.set(k, (links.get(k) || 0) + 1);
      }
      const mean = {};
      for (const f of d.frames)
        for (const [id, p] of entries(f)) {
          const s = (mean[id] ??= { x: 0, y: 0, n: 0 });
          s.x += p.x;
          s.y += p.y;
          s.n++;
        }
      for (const [pair, count] of links) {
        const [a, b] = pair.split("-"),
          u = mean[a],
          v = mean[b];
        c.strokeStyle = colour(d, a);
        c.lineWidth = Math.min(1.6, 0.3 + count * 0.18);
        line(c, u.x / u.n, u.y / u.n, v.x / v.n, v.y / v.n);
      }
      for (const [id, p] of Object.entries(mean))
        if (id !== "ball") marker(c, d, id, { x: p.x / p.n, y: p.y / p.n }, selected, 1.55);
    } else {
      const density = new Float32Array(105 * 68);
      for (const f of mode === "player" ? d.frames.slice(0, index + 1) : d.frames)
        for (const [id, p] of mode === "player"
          ? f.mapped && f.points[selected]?.x != null
            ? [[selected, f.points[selected]]]
            : []
          : entries(f)) {
          if ((mode === "player" ? id !== selected : d.roster[id].team !== mode) || p.state === "interpolated")
            continue;
          const x = Math.round(p.x),
            y = Math.round(p.y);
          for (let a = Math.max(0, x - 7); a <= Math.min(104, x + 7); a++)
            for (let b = Math.max(0, y - 7); b <= Math.min(67, y + 7); b++)
              density[b * 105 + a] += Math.max(0, 49 - (x - a) ** 2 - (y - b) ** 2);
        }
      const peak = Math.max(1, ...density);
      density.forEach((v, i) => {
        if (!v) return;
        const ratio = Math.sqrt(v / peak);
        c.fillStyle = "hsla(" + (58 - 55 * ratio) + ",100%,60%," + Math.min(0.93, ratio * 1.8) + ")";
        c.fillRect(i % 105, Math.floor(i / 105), 1, 1);
      });
    }
    cache = { key, canvas };
  }
  ctx.save();
  if (mode !== "passes") ctx.filter = "blur(10px)";
  ctx.drawImage(cache.canvas, 0, 0, 105, 68);
  ctx.restore();
}
function tactics(d, f, mode) {
  const players = entries(f).filter(([id]) => d.roster[id].team);
  if (mode === "control" && new Set(players.map(([id]) => d.roster[id].team)).size === 2) {
    for (let y = 0; y < 68; y += 2)
      for (let x = 0; x < 105; x += 2) {
        let best = Infinity,
          id;
        for (const [key, p] of players) {
          const dist = (x + 1 - p.x) ** 2 + (y + 1 - p.y) ** 2;
          if (dist < best) {
            best = dist;
            id = key;
          }
        }
        ctx.fillStyle = colour(d, id) + "65";
        ctx.fillRect(x, y, Math.min(2, 105 - x), 2);
      }
  }
  if (mode === "shape")
    for (const [team, s] of Object.entries(f.shape)) {
      const pts = players
        .filter(([id]) => d.roster[id].team === team && d.roster[id].role === "player")
        .map(([, p]) => p);
      const x = Math.min(...pts.map((p) => p.x)),
        y = Math.min(...pts.map((p) => p.y));
      ctx.fillStyle = ink[team] + "33";
      ctx.fillRect(x, y, s.depth, s.width);
      ctx.strokeStyle = ink[team];
      ctx.strokeRect(x, y, s.depth, s.width);
      if (s.line != null) {
        ctx.setLineDash([1, 0.55]);
        ctx.lineWidth = 0.38;
        line(ctx, s.line, 0, s.line, 68);
        ctx.setLineDash([]);
      }
    }
  if (mode === "options" && f.owner) {
    const o = f.points[f.owner];
    ctx.lineWidth = 0.36;
    ctx.strokeStyle = gold;
    for (const id of f.options) line(ctx, o.x, o.y, f.points[id].x, f.points[id].y);
    for (const id of f.pressure) circle(ctx, f.points[id].x, f.points[id].y, 2.3, null, "#fff");
  }
}
export function draw(d, i, selected, mode, trails, calibration, focus = {}) {
  const f = d.frames[i];
  const selectedLast = ([a], [b]) => Number(a === selected) - Number(b === selected);
  surface();
  if (["home", "away", "player", "passes"].includes(mode)) staticLayer(d, mode, selected, i);
  else tactics(d, f, mode);
  if ((trails || focus.active) && mode !== "passes") {
    ctx.lineWidth = 0.32;
    for (const [id, p] of entries(f)) {
      if (selected && id !== selected) continue;
      ctx.strokeStyle = focus.active ? gold : colour(d, id) + (selected ? "ee" : "8a");
      ctx.beginPath();
      ctx.moveTo(p.x, p.y);
      for (let j = i - 1; j >= Math.max(0, i - d.fps * (selected ? 6 : 1.6)); j--) {
        const q = d.frames[j].points[id];
        if (
          q?.x == null ||
          q.fragment !== p.fragment ||
          f.segment !== d.frames[j].segment ||
          q.state === "interpolated"
        )
          break;
        ctx.lineTo(q.x, q.y);
      }
      ctx.stroke();
    }
  }
  if (mode !== "passes") {
    const points = entries(f).sort(selectedLast);
    for (const [id, p] of points) if (id !== "ball") marker(ctx, d, id, p, selected, 1.62, focus);
    if (f.points.ball?.x != null) marker(ctx, d, "ball", f.points.ball, selected, 1.62);
  }
  if (calibration)
    for (const pair of calibration)
      if (pair.length === 4) circle(ctx, pair[2] * 105, pair[3] * 68, 1, gold, "white");
  if (d.source.model) {
    const overlay = document.querySelector("#overlay"),
      video = document.querySelector("video");
    overlay.width = 1200;
    overlay.height = 1200 * (video.videoHeight / video.videoWidth || 9 / 16);
    const c = overlay.getContext("2d");
    const target = f.points[selected];
    if (!calibration && focus.active && target?.u != null) {
      const [x, y, r, b] = target.box || [
        target.u - 0.032,
        target.v - 0.12,
        target.u + 0.032,
        target.v + 0.015,
      ];
      c.save();
      c.beginPath();
      c.ellipse(
        ((x + r) / 2) * overlay.width,
        ((y + b) / 2) * overlay.height,
        ((r - x) / 2) * overlay.width + 13,
        ((b - y) / 2) * overlay.height + 14,
        0,
        0,
        Math.PI * 2,
      );
      c.strokeStyle = gold;
      c.lineWidth = 3;
      c.stroke();
      if (focus.dim) {
        c.rect(0, 0, overlay.width, overlay.height);
        c.fillStyle = "#05102191";
        c.fill("evenodd");
      }
      c.restore();
    }
    if (!calibration)
      for (const [id, p] of Object.entries(f.points).sort(selectedLast)) {
        if (p.u != null)
          marker(c, d, id, { x: p.u * overlay.width, y: p.v * overlay.height }, selected, 15, focus);
      }
    if (calibration)
      for (const [u, v] of calibration) circle(c, u * overlay.width, v * overlay.height, 9, gold, "white");
  }
}
export function hit(event, video) {
  const el = event.currentTarget,
    box = el.getBoundingClientRect();
  const scale = video ? 1 : Math.min(box.width / el.width, box.height / el.height);
  const w = video ? box.width : el.width * scale,
    h = video ? box.height : el.height * scale;
  const u = (event.clientX - box.left - (box.width - w) / 2) / w,
    v = (event.clientY - box.top - (box.height - h) / 2) / h;
  return video ? [u, v] : [(u * 114 - left) / 105, (v * 77 - top) / 68];
}
export function ribbon(d, selected) {
  const el = document.querySelector("#ribbon"),
    c = el.getContext("2d"),
    step = el.width / d.frames.length;
  c.clearRect(0, 0, el.width, el.height);
  d.frames.forEach((f, i) => {
    c.fillStyle = ink[d.roster[f.owner]?.team] || "#43536b";
    c.fillRect(i * step, 19, step + 1, 31);
    if (selected && f.points[selected]) {
      c.fillStyle = gold;
      c.fillRect(i * step, 0, step + 0.5, 13);
    }
  });
  for (const e of d.events) {
    if (e.status === "rejected" || (selected && selected !== e.actor && selected !== e.other)) continue;
    c.save();
    c.translate(e.frame * step, 8);
    c.rotate(Math.PI / 4);
    c.fillStyle = e.status === "confirmed" ? gold : "#b8ccde";
    c.fillRect(-5, -5, 10, 10);
    c.restore();
  }
}
