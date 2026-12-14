import { node, report, time, ratio, table, stats, heatmap } from "./player-metrics.js";
const $ = (id) => document.getElementById(id);
let rows = [],
  shown = [],
  requestId = 0;
async function load(url) {
  const r = await fetch("/api/replay/" + url);
  const data = await r.json();
  if (!r.ok) throw Error(data.error);
  return data;
}
window.addEventListener("unhandledrejection", (e) => {
  $("empty").hidden = false;
  $("empty").textContent = e.reason.message;
});
function link(row, i, text) {
  const a = node("a", text);
  a.href = "/replay?" + new URLSearchParams({ player: row.track, frame: i }) + "#" + row.id;
  return a;
}
function title(r) {
  return [r.player.date || "Undated", r.source, time(r.start)].join(" · ");
}
function trends() {
  const key = $("trend").value;
  const values = shown.map((r) => {
    const c = r.totals.counts;
    if (key === "open") return c.off ? (100 * (c.open || 0)) / c.off : null;
    return c.steps ? (60 * r.fps * (key === "distance" ? r.totals.distance : c.sprints || 0)) / c.steps : null;
  });
  const max = key === "open" ? 100 : Math.max(1, ...values);
  $("trendList").replaceChildren();
  shown.forEach((r, i) => {
    const line = node("div", "", "trendLine"),
      v = values[i];
    const bar = node("div", "", "bar"),
      val = node("div", "", "home");
    val.style.width = ((v || 0) * 100) / max + "%";
    bar.append(val);
    line.append(
      link(r, 0, title(r)),
      bar,
      node("strong", v == null ? "—" : v.toFixed(1) + (key === "open" ? "%" : "")),
      node("small", r.player.position + " · " + ratio(r.totals.counts.seen, r.samples) + " tracked"),
    );
    $("trendList").append(line);
  });
}
function display() {
  shown = rows.filter((r) => !$("roleFilter").value || r.player.position === $("roleFilter").value);
  trends();
  const list = $("historyList");
  list.replaceChildren();
  for (const r of shown) {
    const s = node("section", "", "field historyField"),
      p = r.player,
      m = stats(r.totals, r.fps, r.samples),
      c = r.totals.counts;
    s.append(
      node("small", [p.position, p.team, p.number && "#" + p.number].filter(Boolean).join(" · ")),
      node("h3", title(r)),
    );
    const split = node("div", "", "historyGrid");
    split.append(
      c.mapped ? heatmap(r.heat) : node("p", "No mapped movement."),
      table([...m.essential, ...m.pace.slice(0, 2)]),
    );
    s.append(split, node("small", "Pitch orientation as recorded. Heat intensity is relative to this window."));
    const notes = node("div", "", "insights");
    const evidence = r.evidence;
    let group;
    function observation(title, key, text) {
      if (evidence[key] == null) return;
      if (group !== title) notes.append(node("h3", title));
      group = title;
      notes.append(link(r, evidence[key], time(evidence[key] / r.fps) + " · " + text));
    }
    const positive = "Potential strengths",
      improve = "Areas to review";
    observation(positive, "run", c.runs + " estimated support runs. Check the timing of your separation.");
    observation(positive, "recovery", c.recovery + " possible recoveries. Review your approach angle.");
    observation(
      positive,
      "press",
      (c.press / r.fps).toFixed(1) + " s within 3 m of an opposing carrier. Check how you closed the space.",
    );
    observation(improve, "turnover", c.turnover + " possible losses of control. Look for an earlier outlet.");
    observation(improve, "closed", "Outside option range or marked. Check spacing during teammate control.");
    if (!notes.childElementCount) notes.append(node("small", "Too little tactical evidence for feedback."));
    s.append(notes);
    const bottom = node("div", "", "row playerLinks");
    bottom.append(link(r, 0, "Replay ↗"));
    for (const i of r.bookmarks) bottom.append(link(r, i, "★ " + time(i / r.fps)));
    s.append(bottom);
    list.append(s);
  }
}
async function show() {
  const id = ++requestId,
    key = $("profilePicker").value;
  $("appearances").hidden = $("exportPlayer").hidden = true;
  $("empty").hidden = false;
  $("empty").textContent = "Loading appearances…";
  const matches = await load("history?profile=" + key);
  if (id !== requestId) return;
  rows = matches;
  $("empty").hidden = true;
  history.replaceState(null, "", "#" + key);
  $("who").textContent = rows[0].player.name;
  $("roleFilter").replaceChildren(
    new Option("All positions", ""),
    ...Array.from(new Set(rows.map((r) => r.player.position)), (p) => new Option(p, p)),
  );
  $("appearances").hidden = $("exportPlayer").hidden = false;
  display();
}
$("exportPlayer").onclick = () => report(shown);
$("profilePicker").onchange = show;
$("roleFilter").onchange = display;
$("trend").onchange = trends;
async function boot() {
  const { profiles } = await load("profiles");
  if (!Object.keys(profiles).length) {
    $("empty").textContent = "No saved players yet. Save a profile to start tracking a player across matches:";
    $("howto").hidden = false;
    return;
  }
  const selector = $("profilePicker");
  selector.hidden = false;
  for (const [key, p] of Object.entries(profiles))
    selector.add(new Option(p.name + " · " + key.slice(0, 5), key));
  if (Object.hasOwn(profiles, location.hash.slice(1))) selector.value = location.hash.slice(1);
  await show();
}
boot();
