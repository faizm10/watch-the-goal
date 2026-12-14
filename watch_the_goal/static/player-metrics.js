// Both the live panel and the printable report use the same denominators.
export const time = (t) => Math.floor(t / 60) + ":" + (t % 60).toFixed(2).padStart(5, "0");
export const name = (pid, p) => p.name || "Player " + pid;
export function node(tag, text = "", style = "") {
  const n = document.createElement(tag);
  n.textContent = text;
  n.className = style;
  return n;
}
export const ratio = (a, b) => (b ? Math.round((100 * (a || 0)) / b) + "%" : "—");
export function stats(total, fps, samples) {
  const c = total.counts,
    steps = c.steps || 0,
    completed = c["confirmed pass"] || 0,
    attempts = completed + (c["confirmed incomplete pass"] || 0);
  const distance = total.distance;
  const estimated = (k, available) => c[k] ?? (available ? 0 : "—");
  return {
    essential: [
      ["Tracked", time((c.seen || 0) / fps)],
      ["Distance", steps ? distance.toFixed(1) + " m" : "—"],
      ["Top speed", steps ? total.peak.toFixed(1) + " m/s" : "—"],
    ],
    pace: [
      ["Coverage", ratio(c.seen, samples)],
      ["Timed movement", time(steps / fps)],
      ["Average speed", steps ? ((distance * fps) / steps).toFixed(1) + " m/s" : "—"],
      ["Sprints", steps ? c.sprints || 0 : "—"],
    ],
    reviewed: [
      ["Touches tagged", c["confirmed touch"] ?? "—"],
      ["Passes completed / attempted", attempts ? completed + " / " + attempts : "—"],
      ["Completion", ratio(completed, attempts)],
    ],
    involvement: [
      ["Control spells", estimated("spells", c.known)],
      ["Time in control", c.known ? ((c.control || 0) / fps).toFixed(1) + " s" : "—"],
      ["Open during teammate control", ratio(c.open, c.off)],
      ["Support runs", c.off ? c.runs || 0 : "—"],
      ["Losses", estimated("turnover", c.contested)],
      ["Interceptions", estimated("interception", c.contested)],
      ["Recoveries", estimated("recovery", c.contested)],
      ["Progressive carries", estimated("carry", c.directional)],
      ["Shots", estimated("shot", c.directional)],
    ],
    zones: [
      ["Left third", ratio(total.zones[0], c.mapped)],
      ["Middle", ratio(total.zones[1], c.mapped)],
      ["Right third", ratio(total.zones[2], c.mapped)],
    ],
  };
}
export function table(rows) {
  const dl = node("dl", "", "figures");
  for (const [key, v] of rows) dl.append(node("dt", key), node("dd", v));
  return dl;
}
export function heatmap(values) {
  const canvas = node("canvas");
  canvas.width = 540;
  canvas.height = 350;
  const c = canvas.getContext("2d");
  c.fillStyle = "#116754";
  c.fillRect(0, 0, 540, 350);
  c.strokeStyle = "#b9e7d5";
  c.lineWidth = 2;
  const peak = Math.max(...values, 1);
  values.forEach((v, i) => {
    if (!v) return;
    const x = ((i % 18) + 0.5) * 30,
      y = (Math.floor(i / 18) + 0.5) * 35;
    const gradient = c.createRadialGradient(x, y, 0, x, y, 48);
    gradient.addColorStop(0, "#ff8666");
    gradient.addColorStop(0.5, "#ffcf5b");
    gradient.addColorStop(1, "#ffe28500");
    c.fillStyle = gradient;
    c.globalAlpha = Math.sqrt(v / peak);
    c.fillRect(x - 48, y - 48, 96, 96);
  });
  c.globalAlpha = 0.8;
  c.strokeRect(1, 1, 538, 348);
  c.strokeRect(0, 71, 85, 208);
  c.strokeRect(455, 71, 85, 208);
  c.beginPath();
  c.arc(270, 175, 47, 0, Math.PI * 2);
  c.stroke();
  c.beginPath();
  c.moveTo(270, 0);
  c.lineTo(270, 350);
  c.stroke();
  canvas.setAttribute("aria-label", "Relative time spent on the pitch. Brighter cells indicate more samples.");
  return canvas;
}
export function report(rows) {
  const doc = document.implementation.createHTMLDocument("Individual performance");
  const meta = node("meta");
  meta.charset = "utf-8";
  doc.head.append(
    meta,
    node(
      "style",
      "body{font:15px/1.5 system-ui;margin:4% auto;max-width:760px;color:#142235}dl{display:grid;grid-template-columns:1fr 1fr}dd{text-align:right;font-weight:bold}section{break-before:page}img{width:65%}",
    ),
  );
  doc.body.append(
    node("h1", "Individual performance"),
    node(
      "p",
      "Observed windows only. Distance and speeds use contiguous mapped intervals. Roles and identities require review. Missing values are unavailable. Confirmed pass rates cover tagged outcomes only. Estimated involvement uses proximity, not physical contacts.",
    ),
  );
  for (const r of rows) {
    const p = r.player,
      section = node("section");
    section.append(
      node(
        "h2",
        [name(r.track, p), p.number && "#" + p.number, p.position, p.team].filter(Boolean).join(" · "),
      ),
      node(
        "p",
        [r.source, p.date, "Start " + time(r.start), "Through " + time((r.samples - 1) / r.fps)]
          .filter(Boolean)
          .join(" · "),
      ),
    );
    const m = stats(r.totals, r.fps, r.samples);
    section.append(
      node("h3", "Tracked movement"),
      table([...m.essential, ...m.pace]),
      node("h3", "Reviewed outcomes"),
      table(m.reviewed),
      node("h3", "Estimated involvement"),
      table(m.involvement),
    );
    if (r.totals.counts.mapped) {
      const img = node("img");
      img.src = heatmap(r.heat).toDataURL();
      section.append(node("h3", "Time by pitch third"), img, table(m.zones));
    }
    if (r.bookmarks.length)
      section.append(node("p", "Saved plays · " + r.bookmarks.map((i) => time(i / r.fps)).join(", ")));
    for (const [k, i] of Object.entries(r.evidence || {}))
      section.append(node("div", time(i / r.fps) + " · " + k));
    doc.body.append(section);
  }
  const a = node("a");
  a.href = URL.createObjectURL(
    new Blob(["<!doctype html>" + doc.documentElement.outerHTML], { type: "text/html" }),
  );
  a.download = "player-report.html";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
