import { playerTools } from "./players.js";
import { draw, hit, ribbon } from "./pitch.js";

const $ = (id) => document.getElementById(id);
const video = $("video"),
  pitch = $("pitch"),
  seek = $("seek"),
  layer = $("layer");
const kinds = [
  "pass",
  "incomplete pass",
  "touch",
  "turnover",
  "interception",
  "pressure",
  "carry",
  "chance",
  "shot",
  "possible goal",
  "counterattack",
  "defensive transition",
  "goal",
];
const tips = {
  play: "Select a player for a six-second trail. Space plays or pauses. Arrows step one sample.",
  shape:
    "Outfield footprints and mean line of the deepest three. Requires a known attacking direction for lines.",
  options:
    "Gold lines to teammates 3–25 m away with ≥3 m separation from opponents. White rings mark nearby pressure.",
  control: "Nearest observed player in each 2 m cell. Partial coverage can exaggerate control.",
  passes: "Whole window · Mean positions with links weighted by estimated passes. Rejected passes excluded.",
  player: "Through the playhead · Time spent by the selected player. Red shows the highest density.",
  home: "Whole window · Home positions. Red shows the highest density.",
  away: "Whole window · Away positions. Red shows the highest density.",
};
let data,
  index = 0,
  selected = "",
  playing = false,
  anchor = 0,
  pairs = null,
  placing = false,
  follow = "",
  generation = 0,
  noVideo = false;
// Without its video, a replay still plays its tracks against the clock.
const film = () => !!data.source.model && !noVideo;
const frame = () => data.frames[index];
const length = () => data.source.duration || data.frames.length / data.fps;
const format = (t) => Math.floor(t / 60) + ":" + (t % 60).toFixed(2).padStart(5, "0");
const option = (text, value) => new Option(text, value);
function make(tag, text, style) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (style) el.className = style;
  return el;
}
function button(text, action, style) {
  const b = make("button", text, style);
  b.onclick = action;
  return b;
}
function message(err) {
  $("notice").hidden = !err;
  $("notice").textContent = err?.message || err || "";
}
window.addEventListener("unhandledrejection", (e) => message(e.reason));
async function request(path, body, binary = false, options = null) {
  const response = await fetch(
    "/api/replay/" + path,
    options ||
      (body
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
        : {}),
  );
  if (!response.ok) throw Error((await response.json()).error);
  return binary ? response.blob() : response.json();
}
function modal(id) {
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  if (id) $(id).showModal();
}
function pause() {
  panel.stop();
  playing = false;
  video.pause();
  $("play").textContent = "▶";
}
function jump(i) {
  if (pairs || placing) {
    pairs = null;
    placing = false;
  }
  pause();
  index = Math.min(data.frames.length - 1, Math.max(0, i));
  if (film()) video.currentTime = frame().t;
  render();
}
function tick() {
  if (!playing) return;
  const t = film()
    ? video.currentTime
    : ((performance.now() - anchor) * parseFloat($("rate").value)) / 1000;
  if (panel.advance(Math.floor(t * data.fps))) return;
  if (t >= length() || (film() && video.ended)) {
    jump(data.frames.length - 1);
    return;
  }
  const next = Math.min(data.frames.length - 1, Math.floor(t * data.fps + 1e-6));
  if (next !== index) {
    index = next;
    render();
  }
  requestAnimationFrame(tick);
}
async function toggle() {
  if (playing) {
    pause();
    return;
  }
  pairs = null;
  placing = false;
  if (index === data.frames.length - 1) jump(0);
  if (film()) await video.play();
  anchor = performance.now() - (frame().t * 1000) / parseFloat($("rate").value);
  playing = true;
  $("play").textContent = "Ⅱ";
  tick();
}
$("play").onclick = toggle;
$("back").onclick = () => jump(index - 1);
$("next").onclick = () => jump(index + 1);
seek.oninput = () => jump(+seek.value);
$("rate").onchange = () => {
  video.playbackRate = parseFloat($("rate").value);
  anchor = performance.now() - (frame().t * 1000) / video.playbackRate;
};
$("sound").onclick = () => {
  video.muted = !video.muted;
  $("sound").textContent = video.muted ? "Unmute" : "Mute";
};
video.onloadedmetadata = () => {
  video.classList.toggle("portrait", video.videoHeight > video.videoWidth);
  video.playbackRate = parseFloat($("rate").value);
  if (data) render();
};
function showMissing(on) {
  noVideo = on;
  $("missing").hidden = !on;
  $("camera").classList.toggle("missing", on);
  if (on) $("sound").hidden = $("clip").hidden = true;
}
video.onerror = async () => {
  if (!data?.source.model || !video.getAttribute("src")) return;
  const id = data.id;
  let gone = false;
  try {
    gone = (await fetch(video.src, { headers: { Range: "bytes=0-0" } })).status === 404;
  } catch {
    // The app itself isn't answering, so the file may be fine.
  }
  if (id !== data.id) return;
  pause();
  $("missing").replaceChildren(
    make("strong", gone ? "This replay's video file is missing" : "This replay's video couldn't be played"),
    make(
      "span",
      gone
        ? "The tracks, events and player stats are still here and still play. To see the video, analyse the recording again. It opens as a new replay without your corrections."
        : "Check that Watch the Goal is still running, then reload the page. The tracks, events and player stats still work.",
    ),
  );
  showMissing(true);
};
window.onkeydown = (e) => {
  if (
    !data ||
    document.querySelector("dialog[open]") ||
    e.target.closest("input,textarea,select") ||
    (e.code === "Space" && e.target.closest("button"))
  )
    return;
  if (e.code === "Space") {
    e.preventDefault();
    toggle();
  }
  if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
    e.preventDefault();
    jump(index + (e.key === "ArrowRight" ? 1 : -1));
  }
};
function tab(name) {
  $("review").hidden = name !== "review";
  $("selection").hidden = name === "players";
  $("openReview").textContent = name === "review" ? "Done reviewing" : "Review & correct";
  for (const b of document.querySelectorAll("[data-tab]")) {
    b.classList.toggle("active", b.dataset.tab === name);
    $(b.dataset.tab).hidden = b.dataset.tab !== name;
  }
  if (name !== "review") panel.clearPreview();
  if (name === "players") panel.sync();
  if (name !== "review" && (pairs || placing)) {
    pairs = null;
    placing = false;
    render();
  }
}
for (const b of document.querySelectorAll("[data-tab]")) b.onclick = () => tab(b.dataset.tab);
$("question").onclick = () => {
  tab("ask");
  $("prompt").focus();
};
$("openReview").onclick = () => {
  pause();
  tab($("review").hidden ? "review" : selected ? "players" : "report");
};
function choose(id) {
  select(id);
  tab(id === "ball" ? "report" : "players");
}
function select(id) {
  if (!data.roster[id]) id = "";
  selected = id;
  const spotlight = id && id !== "ball" ? id : null;
  ribbon(data, spotlight);
  $("trackedKey").hidden = !spotlight;
  if (id && !Array.from($("track").options).some((o) => o.value === id)) $("track").add(option(id, id));
  $("track").value = id;
  if ((!id || id === "ball") && layer.value === "player") layer.value = "play";
  const player = data.roster[id];
  $("team").value = player?.team || "";
  $("role").value = player?.role || "player";
  for (const el of ["team", "role", "assign", "other", "swap"]) $(el).disabled = !id || id === "ball";
  $("correctHint").hidden = !!id && id !== "ball";
  $("other").replaceChildren(
    ...[...new Set([...Object.keys(frame().points), ...Object.keys(data.stats).slice(0, 300)])]
      .filter((p) => p !== id && p !== "ball")
      .map((p) => option(p, p)),
  );
  panel.select(data, id);
  render();
}
$("track").onchange = () => ($("review").hidden ? choose : select)($("track").value);
layer.onchange = () => {
  if (layer.value === "passes") panel.follow(false);
  if (layer.value === "player" && (!selected || selected === "ball")) select(Object.keys(data.stats)[0] || "");
  render();
};
$("trails").onchange = () => render();
function render() {
  const f = frame(),
    p = f.points[selected],
    r = data.roster[selected];
  seek.value = index;
  $("clock").textContent = format(f.t) + " / " + format(length());
  pitch.hidden = !f.mapped && !pairs;
  layer.disabled = !f.mapped;
  $("trails").disabled = !f.mapped;
  $("hint").textContent = pairs
    ? pairs.length === 4 && pairs[3].length === 4
      ? "Check the pairs, then apply this mapping to the entire shot."
      : pairs.at(-1)?.length === 2
        ? "Click the corresponding landmark on the pitch."
        : "Click video landmark " + (pairs.length + 1) + " of 4."
    : placing
      ? "Click the corrected position on the pitch."
      : !f.mapped
        ? "Camera coordinates only. Open Review to calibrate the pitch."
        : (f.mapping === "propagated" ? "Estimated camera motion · " : "") + tips[layer.value];
  $("apply").hidden = !(pairs?.length === 4 && pairs[3].length === 4);
  $("map").textContent = pairs ? "Cancel calibration" : "Calibrate shot";
  $("suggest").hidden =
    !data.proposals?.[f.segment] || !!pairs || (index > 0 && data.frames[index - 1].segment === f.segment);
  $("place").textContent = placing ? "Cancel position" : "Set position";
  $("place").disabled = !selected || !f.mapped;
  $("remove").disabled = !p;
  const desc = selected
    ? [
        selected,
        r.team,
        r.role,
        r.assignment,
        p?.state || "missing",
        p?.confidence != null ? "score " + p.confidence.toFixed(2) : "",
      ]
        .filter(Boolean)
        .join(" · ")
    : f.owner
      ? "In possession: " + f.owner + " (estimated)"
      : "No clear possession";
  $("detail").replaceChildren(make("strong", desc));
  if (selected && p?.x != null)
    $("detail").append(make("div", "Position " + p.x.toFixed(1) + ", " + p.y.toFixed(1) + " m"));
  if (!selected)
    $("detail").append(
      make(
        "div",
        "Ball " +
          (f.points.ball?.state || "missing") +
          " · " +
          Object.keys(f.points).filter((id) => id !== "ball").length +
          " people",
      ),
    );
  $("shape").replaceChildren(
    ...[
      ["Width", "width", " m"],
      ["Depth", "depth", " m"],
      ["Footprint", "area", " m²"],
      ["Back line x", "line", " m"],
      ["Bands", "bands", ""],
    ].map(([name, k, unit]) => {
      const row = make("tr", "");
      row.append(make("td", name));
      for (const team of ["home", "away"]) {
        const val = f.shape[team]?.[k];
        row.append(make("td", val == null ? "—" : Array.isArray(val) ? val.join("–") : val + unit));
      }
      return row;
    }),
  );
  panel.sync();
  const preview = panel.previewId();
  draw(
    data,
    index,
    preview || selected,
    preview ? "play" : layer.value,
    $("trails").checked,
    pairs,
    preview ? { active: true, dim: true } : panel.followMode(),
  );
}
function report() {
  const a = data.possession.home || 0,
    b = data.possession.away || 0,
    n = data.frames.length;
  const measured = data.frames.some((f) => f.mapped);
  $("coverage").hidden = measured;
  $("metrics").hidden = !measured;
  const bar = make("div", "", "bar"),
    row = make("div", "", "row");
  for (const [value, team] of [
    [a, "home"],
    [b, "away"],
  ]) {
    const part = make("span", "", team);
    part.style.width = (100 * value) / n + "%";
    bar.append(part);
  }
  const share = (value, team, style) => {
    const cell = make("div", "", "share" + (team === "away" ? " right" : ""));
    cell.append(
      make("small", team === "home" ? "Home" : "Away"),
      make("strong", a + b ? ((100 * value) / n).toFixed(1) + "%" : "—", style),
    );
    return cell;
  };
  row.append(share(a, "home", "blue"), make("div", "", "spacer"), share(b, "away", "red"));
  const unknown = make("span", "", "");
  unknown.style.flex = "1";
  bar.insertBefore(unknown, bar.lastChild);
  $("shares").replaceChildren(
    row,
    bar,
    make(
      "small",
      ((n - a - b) / data.fps).toFixed(1) +
        " s with no clear owner. Possession goes to the nearest player within 2 m of the ball, across the whole window.",
    ),
  );
}
$("calibrate").onclick = () => tab("review");
function events() {
  const list = $("list");
  list.replaceChildren();
  for (const e of data.events) {
    if ($("filter").value && e.kind !== $("filter").value) continue;
    const entry = make("div", "", "entry"),
      row = make("div", "", "row");
    row.append(
      button(format(e.t), () => jump(e.frame), "time"),
      make("strong", [e.kind, e.actor, e.other].filter(Boolean).join(" · ")),
    );
    entry.append(row, make("small", e.status + " · " + e.reason));
    for (const status of ["confirmed", "rejected"]) {
      if (status !== e.status)
        entry.append(
          button(status === "confirmed" ? "Confirm" : "Reject", () =>
            edit({ action: "event", frame: e.frame, kind: e.kind, status, actor: e.actor }),
          ),
        );
    }
    list.append(entry);
  }
  if (!list.childElementCount)
    list.append(
      make("p", "No events match this filter. Pick another type, or use Review & correct to add one."),
    );
}
$("filter").replaceChildren(option("All events", ""), ...kinds.map((k) => option(k, k)));
$("kind").replaceChildren(...kinds.map((k) => option(k === "pass" ? "completed pass" : k, k)));
$("filter").onchange = events;
function install(d, fresh) {
  pause();
  generation++;
  data = d;
  pairs = null;
  placing = false;
  const film = !!d.source.model;
  if (fresh) showMissing(false);
  if (fresh) {
    index = 0;
    selected = "";
    layer.value = "play";
    $("filter").value = "";
    tab("report");
    if (film) video.src = "/api/replay/video?id=" + d.id;
    else {
      video.removeAttribute("src");
      video.load();
    }
    $("title").title = d.source.name;
    const filename = d.source.name.replace(/\.[^.]+$/, "");
    $("title").textContent =
      film && filename.length > 48 ? "…" + filename.slice(-44).replaceAll("_", " ") : d.source.name;
    $("direction").value = "unknown";
    $("provenance").textContent =
      (film ? d.source.model + " · " + d.fps + " Hz · estimated tracks" : "Open tracking · " + d.fps + " Hz") +
      " · from " +
      format(d.source.start);
    $("motion").checked = false;
    $("camera").hidden = $("mapping").hidden = $("sound").hidden = $("clip").hidden = !film;
    pitch.parentElement.classList.toggle("video", film);
    $("credit").textContent = film
      ? "Local video · Kit groups and identities are estimates. A ? marks a predicted number. People may include spectators. Check calibration for drift."
      : "Tracking by Metrica Sports · Sample Game 1 · Provider visibility unspecified. No accompanying video. ";
    if (!film) {
      const a = make("a", "View source ↗");
      a.href = "https://github.com/metrica-sports/sample-data";
      a.target = "_blank";
      a.rel = "noreferrer";
      $("credit").append(a);
    }
    history.replaceState(null, "", "/replay#" + d.id);
  }
  $("intro").hidden = true;
  $("work").hidden = false;
  seek.max = d.frames.length - 1;
  $("answer").replaceChildren();
  $("send").disabled = false;
  $("undo").disabled = !d.edits.length;
  $("revision").textContent = d.edits.length + " corrections saved locally";
  $("track").replaceChildren(
    option("Select a player or ball", ""),
    ...Object.entries(d.roster)
      .slice(0, 300)
      .map(([id, r]) =>
        option(
          [id, r.name, r.number ? "#" + r.number : r.ocr && "#" + r.ocr.value + "?", r.team, r.role]
            .filter(Boolean)
            .join(" · "),
          id,
        ),
      ),
  );
  const metrics = d.source.identity;
  const identity = $("identityOverview");
  identity.hidden = !metrics;
  if (metrics) {
    identity.replaceChildren(
      make("h2", "Player tracking"),
      make("p", d.fps + " Hz · " + metrics.links + " automatic links"),
      make(
        "small",
        (d.source.ocr_weights
          ? metrics.numbers + " fragments with repeated jersey readings."
          : "Number reader off.") +
          " Check estimates in Players. Camera tracks may include people outside the match.",
      ),
    );
    identity.append(button("Find a player", () => choose("")));
  }
  report();
  events();
  select(selected);
}
async function openReplay(key) {
  follow = "";
  pause();
  message("Loading tracking…");
  modal();
  const id = ++generation;
  const d = await request("result?id=" + encodeURIComponent(key));
  if (id === generation) {
    message("");
    install(d, true);
  }
}
async function edit(change) {
  pause();
  message("");
  const id = generation;
  const d = await request("edit", { id: data.id, revision: data.revision, edit: change });
  if (id === generation) install(d, false);
}
const change = (action, extra = {}) => edit({ action, frame: index, track: selected, ...extra });
$("undo").onclick = () => edit("undo");
$("mark").onclick = () =>
  change("event", {
    kind: $("kind").value,
    status: "confirmed",
    actor: selected && selected !== "ball" ? selected : null,
  });
$("assign").onclick = () => change("assign", { team: $("team").value || null, role: $("role").value });
$("remove").onclick = () => change("remove");
$("swap").onclick = () => change("swap", { other: $("other").value });
$("place").onclick = () => {
  pause();
  pairs = null;
  placing = !placing;
  render();
};
$("map").onclick = () => {
  pause();
  placing = false;
  pairs = pairs ? null : [];
  render();
};
$("suggest").onclick = () => {
  pause();
  placing = false;
  pairs = data.proposals[frame().segment].map((pt, i) =>
    pt.concat(
      [
        [0, 0],
        [1, 0],
        [1, 1],
        [0, 1],
      ][i],
    ),
  );
  render();
};
$("apply").onclick = () =>
  change("map", { pairs, follow: $("motion").checked, direction: $("direction").value });
for (const canvas of [pitch, $("overlay")])
  canvas.onclick = (e) => {
    const cam = canvas !== pitch,
      [u, v] = hit(e, cam);
    if (u < 0 || u > 1 || v < 0 || v > 1) return;
    if (pairs) {
      if (cam && pairs.length < 4 && pairs.at(-1)?.length !== 2) pairs.push([u, v]);
      else if (!cam && pairs.at(-1)?.length === 2) pairs.at(-1).push(u, v);
      render();
      return;
    }
    if (placing && cam) return;
    if (placing && !cam) {
      change("place", { x: 105 * u, y: 68 * v });
      return;
    }
    let best = 0.036,
      id = "";
    for (const [key, p] of Object.entries(frame().points)) {
      if (cam && p.box && u >= p.box[0] && u <= p.box[2] && v >= p.box[1] && v <= p.box[3]) {
        const score = Math.abs(u - p.u);
        if (score < best) {
          id = key;
          best = score;
        }
        continue;
      }
      const dist = Math.hypot(u - (cam ? p.u : p.x / 105), 0.65 * (v - (cam ? p.v : p.y / 68)));
      if (dist < best) {
        id = key;
        best = dist;
      }
    }
    if (!$("review").hidden) select(id);
    else choose(id);
  };
$("query").onsubmit = async (e) => {
  e.preventDefault();
  const id = generation;
  $("send").disabled = true;
  const answer = $("answer");
  answer.textContent = "Checking the tracking…";
  try {
    const reply = await request("ask", {
      id: data.id,
      question: $("prompt").value,
      ollama: $("ollama").checked,
    });
    if (id !== generation) return;
    answer.replaceChildren(make("small", reply.provider + " · " + reply.plan.tool), make("p", reply.answer));
    for (const l of reply.links)
      answer.append(
        button(format(l.t) + "  " + l.label, () => {
          layer.value = ["gaps", "shape", "overloads"].includes(reply.plan.tool)
            ? "shape"
            : ["options", "pressure"].includes(reply.plan.tool)
              ? "options"
              : "play";
          select(l.track || "");
          jump(l.frame);
        }),
      );
    answer.append(make("small", reply.note));
  } catch (err) {
    answer.textContent = err.message;
  } finally {
    $("send").disabled = false;
  }
};
for (const b of $("ideas").children)
  b.onclick = () => {
    $("prompt").value = b.textContent;
    $("query").requestSubmit();
  };
async function refresh() {
  const jobs = await request("jobs");
  const queue = $("queue");
  queue.replaceChildren();
  let pending = false;
  for (const job of jobs) {
    const entry = make("div", "", "entry"),
      spec = job.spec;
    entry.append(
      make("strong", spec.title),
      make(
        "small",
        format(spec.start) +
          " · " +
          (spec.seconds ? format(spec.seconds) : "To end") +
          " · " +
          (spec.model || "Metrica Sports") +
          (spec.ocr ? " · Jersey OCR" : ""),
      ),
    );
    const row = make("div", "", "row");
    if (job.status === "ready") {
      if (follow === job.id && $("jobs").open) return openReplay(job.id);
      row.append(button("Open replay", () => openReplay(job.id), "primary"));
      if (spec.model && !spec.full)
        row.append(button("Process full match", async () => watch(await request("full", { id: job.id }))));
    } else if (["cancelled", "failed", "interrupted"].includes(job.status)) {
      row.append(button("Resume", async () => watch(await request("retry", { id: job.id }))));
    } else {
      pending = true;
      const progress = document.createElement("progress");
      progress.value = job.progress;
      row.append(
        progress,
        button("Cancel", async () => {
          await request("cancel", { id: job.id });
          follow = "";
        }),
      );
    }
    entry.append(make("p", job.message), row);
    queue.append(entry);
  }
  if (!jobs.length) queue.textContent = "No matches yet. Import a video or open the Metrica sample.";
  if (pending && $("jobs").open) setTimeout(refresh, 700);
}
function watch(job) {
  follow = job.id;
  modal("jobs");
  refresh();
}
$("library").onclick = () => {
  pause();
  follow = "";
  modal("jobs");
  refresh();
};
async function ocrStatus() {
  const { installed } = await request("ocr");
  $("ocr").disabled = !installed;
  $("ocr").checked = installed;
  $("getOcr").hidden = installed;
  $("ocrStatus").textContent = installed
    ? "Repeated readings help reconnect returning players."
    : "Tracking works without number recognition.";
}
$("getOcr").onclick = async () => {
  $("getOcr").disabled = true;
  try {
    const res = await fetch("/api/models/jersey-crnn/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    let { job, error } = await res.json();
    if (!job) throw Error(error);
    while (job.status === "running") {
      $("ocrStatus").textContent = "Downloading the number reader…";
      await new Promise((resolve) => setTimeout(resolve, 500));
      job = await (await fetch("/api/jobs/" + job.id)).json();
    }
    if (job.status !== "done") throw Error(job.error || "Download failed.");
    await ocrStatus();
  } catch (e) {
    $("ocrStatus").textContent = e.message;
  } finally {
    $("getOcr").disabled = false;
  }
};
$("add").onclick = $("upload").onclick = () => {
  pause();
  $("seconds").value = "";
  modal("imports");
  ocrStatus();
};
$("type").onchange = () => {
  $("videoFields").hidden = $("type").value !== "video";
};
$("demo").onclick = async () => {
  $("demo").disabled = true;
  try {
    watch(await request("sample", { start: 0, seconds: 90 }));
  } finally {
    $("demo").disabled = false;
  }
};
$("source").onsubmit = async (e) => {
  e.preventDefault();
  const start = +$("start").value,
    seconds = +$("seconds").value;
  $("submit").disabled = true;
  $("submit").textContent = "Importing…";
  message("");
  try {
    if ($("type").value === "sample") watch(await request("sample", { start, seconds }));
    else {
      const file = $("file").files[0];
      if (!file) throw Error("Choose a video file first.");
      const params = new URLSearchParams({
        start,
        seconds,
        model: $("model").value,
        name: file.name,
        ocr: $("ocr").checked ? "1" : "0",
      });
      watch(
        await request("video?" + params, null, false, {
          method: "PUT",
          headers: { "X-Replay": "1" },
          body: file,
        }),
      );
    }
  } catch (err) {
    modal();
    message(err);
  } finally {
    $("submit").disabled = false;
    $("submit").textContent = "Start processing";
  }
};
$("export").onclick = () => {
  pause();
  modal("exports");
};
function save(blob, name) {
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(blob);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  modal();
}
$("json").onclick = () => save(new Blob([JSON.stringify(data)], { type: "application/json" }), "replay.json");
$("parquet").onclick = async () => {
  modal();
  save(await request("parquet?id=" + data.id, null, true), "tracks.parquet");
};
$("clip").onclick = async () => {
  modal();
  message("Rendering clip…");
  save(
    await request(
      "clip",
      { id: data.id, start: Math.max(0, frame().t - 5), end: Math.min(length(), frame().t + 5) },
      true,
    ),
    "play.mp4",
  );
  message("");
};
$("summary").onclick = () => {
  const doc = document.implementation.createHTMLDocument("Match report");
  const meta = doc.createElement("meta");
  meta.charset = "utf-8";
  doc.head.append(meta);
  doc.head.append(
    make(
      "style",
      "body{font:16px/1.6 system-ui;margin:5% auto;max-width:850px;color:#142235} img{width:100%} table{width:100%;text-align:left} td{border-top:1px solid #ddd}",
    ),
  );
  doc.body.append(
    make("h1", data.source.name),
    make(
      "p",
      "From " +
        format(data.source.start) +
        " · " +
        format(length()) +
        " window · " +
        data.fps +
        " Hz · " +
        data.edits.length +
        " corrections",
    ),
    make(
      "p",
      !data.frames.some((f) => f.owner)
        ? "Possession unavailable."
        : "Estimated possession by proximity within 2 m. " +
            ["home", "away"]
              .map((s) => s + " " + ((data.possession[s] || 0) / data.fps).toFixed(1) + " s")
              .join(" · "),
    ),
    make(
      "p",
      "Gaps and interpolated balls excluded. Team labels, mapping and ownership may be wrong. Measurements cover mapped observations only.",
    ),
  );
  if (frame().mapped) {
    const img = doc.createElement("img");
    img.src = pitch.toDataURL();
    doc.body.append(
      make("h2", layer.selectedOptions[0].text + " · " + format(frame().t)),
      img,
      $("shape").parentNode.cloneNode(true),
    );
  }
  doc.body.append(make("h2", "Movement"));
  for (const [id, s] of Object.entries(data.stats))
    if (s.steps)
      doc.body.append(
        make(
          "div",
          id +
            " · " +
            s.distance.toFixed(1) +
            " m · peak " +
            s.peak.toFixed(1) +
            " m/s · " +
            s.sprints +
            " sprints",
        ),
      );
  doc.body.append(make("h2", "Event review"));
  for (const e of data.events)
    doc.body.append(
      make("div", [format(e.t), e.kind, e.actor, e.other, e.status, e.reason].filter(Boolean).join(" · ")),
    );
  save(
    new Blob(["<!doctype html>" + doc.documentElement.outerHTML], { type: "text/html" }),
    "match-report.html",
  );
};
const panel = playerTools({
  state: () => ({ index }),
  choose,
  jump,
  change,
  pause,
  request,
  tab,
  modal,
  render,
  toggle,
});
async function boot() {
  const params = new URLSearchParams(location.search);
  const jobs = await request("jobs");
  const saved =
    jobs.find((j) => j.id === location.hash.slice(1) && j.status === "ready") ||
    jobs.find((j) => j.status === "ready");
  if (saved) {
    await openReplay(saved.id);
    const pid = params.get("player");
    if (params.has("player") && Object.hasOwn(data.stats, pid)) {
      choose(pid);
      panel.follow(true);
      const i = Number(params.get("frame"));
      jump(Number.isInteger(i) ? i : 0);
    }
    return;
  }
  $("intro").hidden = false;
  if (jobs.length) $("library").click();
}
boot();
