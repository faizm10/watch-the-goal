import { name, node, table, stats, time, report } from "./player-metrics.js";
const $ = (id) => document.getElementById(id);
function button(label, action, cls = "") {
  const b = node("button", label, cls);
  b.type = "button";
  b.onclick = action;
  return b;
}
const label = (pid, p) =>
  [
    p.name || pid,
    p.number ? "#" + p.number : p.ocr && "#" + p.ocr.value + "?",
    p.team || "Unknown",
    p.position || p.role,
  ]
    .filter(Boolean)
    .join(" · ");
export function playerTools({ state, choose, jump, change, pause, request, tab, modal, render, toggle }) {
  let replay,
    player,
    evidence,
    following = false,
    ranges = [],
    sequence = [],
    selection = 0,
    catalog,
    preview,
    appearances;
  const current = () => replay.roster[player];
  const followMode = () => ({ active: following, dim: following && $("dim").checked });
  function roster(limit = 100) {
    const query = $("search").value.trim().toLowerCase();
    const list = $("roster");
    list.replaceChildren();
    for (const [pid, samples] of appearances) {
      const p = replay.roster[pid];
      if (![pid, label(pid, p)].join(" ").toLowerCase().includes(query)) continue;
      if (list.children.length >= limit) {
        list.append(button("Show more tracks", () => roster(limit + 100)));
        break;
      }
      const b = button(
        "",
        () => {
          choose(pid);
          if (samples.length && !replay.frames[state().index].points[pid]) jump(p.ocr?.frame ?? samples[0]);
        },
        "person row",
      );
      b.append(
        node("span", p.number || (p.ocr ? p.ocr.value + "?" : pid), "badge " + (p.team || "")),
        node("span", p.name || pid),
        node("small", p.position || p.team || p.role),
        node("span", time(samples.length / replay.fps), "mono"),
      );
      b.title = label(pid, p);
      list.append(b);
    }
    if (!list.children.length) list.append(node("small", "No matching players in this window."));
  }
  $("search").oninput = () => roster();
  function reset(d) {
    if (replay !== d) {
      replay = d;
      const byPlayer = new Map(Object.keys(d.stats).map((id) => [id, []]));
      d.frames.forEach((f, i) => {
        for (const key of Object.keys(f.points)) byPlayer.get(key)?.push(i);
      });
      appearances = [...byPlayer].sort(
        ([a, x], [b, y]) =>
          Number(!!d.roster[b].profile) - Number(!!d.roster[a].profile) || y.length - x.length,
      );
      $("search").value = "";
      roster();
    }
  }
  function previewId() {
    return !$("review").hidden && preview?.index === state().index ? preview.id : null;
  }
  function clearPreview() {
    if (!preview) return;
    preview = null;
    $("joinNote").textContent = "Preview a fragment before reconnecting it to " + player + ".";
    render();
  }
  $("fragment").onchange = clearPreview;
  function fragments() {
    preview = null;
    const select = $("fragment");
    select.replaceChildren();
    const term = $("findFragment").value.trim().toLowerCase();
    $("findFragment").hidden = !player || appearances.length < 150;
    if (player) {
      for (const [other, indices] of appearances) {
        if (term && !(other + " " + label(other, replay.roster[other])).toLowerCase().includes(term)) continue;
        if (select.length >= 150) break;
        if (
          !indices.length ||
          other === player ||
          replay.roster[other].profile ||
          indices.some((i) => replay.frames[i].points[player])
        )
          continue;
        const o = new Option(other + " · " + time(indices[0] / replay.fps), other);
        o.dataset.frame = indices[0];
        select.add(o);
      }
    }
    $("previewFragment").disabled = $("join").disabled = select.disabled = !select.length;
    $("joinNote").textContent = select.length
      ? "Preview the fragment. Reconnect assigns its entire track to " + player + ". Undo reverses this."
      : "No non-overlapping fragments. Use Swap IDs to fix switches.";
  }
  $("findFragment").oninput = fragments;
  $("inspectLink").onclick = () => jump(+$("linked").selectedOptions[0].dataset.frame);
  $("separate").onclick = () => change("separate", { other: $("linked").value });
  function showLinks() {
    const p = player && current();
    const links = p?.automatic || [];
    $("autoLinks").hidden = !links.length;
    $("linked").replaceChildren();
    for (const link of links) {
      const o = new Option(time(link.first / replay.fps) + " · " + link.id + " · " + link.reason, link.id);
      o.dataset.frame = link.original.ocr?.frame ?? link.first;
      $("linked").add(o);
    }
    $("readings").replaceChildren();
    $("readings").hidden = !p?.ocr && !links.length;
    if (p?.ocr) {
      const o = p.ocr;
      const votes = links.reduce(
        (n, l) => n + (l.original.ocr?.value === o.value ? l.original.ocr.votes : 0),
        o.votes,
      );
      $("readings").append(button("Estimated #" + o.value + " · " + votes + " reads ↗", () => jump(o.frame)));
      if (o.ambiguous)
        $("readings").append(node("small", "Another similar shirt has this number. Check the identity."));
    }
    if (links.length) $("readings").append(button(links.length + " automatic links ↗", () => tab("review")));
  }
  $("previewFragment").onclick = () => {
    preview = { id: $("fragment").value, index: +$("fragment").selectedOptions[0].dataset.frame };
    jump(preview.index);
    $("joinNote").textContent =
      "Previewing " +
      preview.id +
      " in gold at " +
      time(preview.index / replay.fps) +
      ". Reconnect assigns its entire track to " +
      player +
      ".";
  };
  $("join").onclick = () => change("join", { other: $("fragment").value });
  function stop() {
    sequence = [];
    $("highlights").textContent = "▶ Highlights";
  }
  function follow(on) {
    following = on;
    $("follow").textContent = on ? "Following ✓" : "Follow player";
    $("follow").setAttribute("aria-pressed", on);
    $("dim").disabled = !on;
    if (on) {
      $("trails").checked = true;
      if ($("layer").value === "passes") $("layer").value = "play";
    }
  }
  $("follow").onclick = () => {
    follow(!following);
    render();
  };
  $("dim").onchange = render;
  $("rosterBack").onclick = () => choose("");
  $("heat").onclick = () => {
    $("layer").value = $("layer").value === "player" ? "play" : "player";
    render();
  };
  $("endWindow").onclick = () => jump(replay.frames.length - 1);
  $("fix").onclick = () => tab("review");
  $("bookmark").onclick = () => change("bookmark");
  $("nextMoment").onclick = () =>
    jump((evidence.moments.find((m) => m.frame > state().index) || evidence.moments[0]).frame);
  $("prevMoment").onclick = () =>
    jump((evidence.moments.findLast((m) => m.frame < state().index) || evidence.moments.at(-1)).frame);
  function playNext() {
    const [first, ...rest] = sequence;
    jump(first.start);
    sequence = [first, ...rest];
    $("highlights").textContent = "Stop sequence";
    toggle();
  }
  $("highlights").onclick = () => {
    if (sequence.length) {
      pause();
      return;
    }
    follow(true);
    sequence = ranges.slice();
    playNext();
  };
  function advance(i) {
    if (!sequence.length || i <= sequence[0].end) return false;
    const done = sequence.shift();
    if (sequence.length) playNext();
    else jump(done.end);
    return true;
  }
  function moments() {
    const list = $("moments");
    list.replaceChildren();
    ranges = [];
    for (const m of evidence.moments) {
      const b = button("", () => jump(m.frame), "moment row");
      b.dataset.frame = m.frame;
      b.append(
        node("span", time(m.frame / replay.fps), "mono"),
        node("span", m.label),
        node("small", m.status),
      );
      list.append(b);
      if (!["confirmed", "saved", "tracked"].includes(m.status)) continue;
      const start = Math.max(0, m.frame - 3 * replay.fps),
        end = Math.min(replay.frames.length - 1, m.frame + 2 * replay.fps);
      if (ranges.length && ranges.at(-1).end >= start) ranges.at(-1).end = end;
      else ranges.push({ start, end });
    }
    $("prevMoment").disabled = $("nextMoment").disabled = !evidence.moments.length;
    $("highlights").disabled = !ranges.length;
    $("sequenceNote").textContent = ranges.length
      ? "Sequence uses confirmed events, saved plays and tracked sprints only."
      : "Confirm an event or save a play to build a sequence. Estimates are excluded.";
  }
  async function select(d, id) {
    const same = player === id && replay?.id === d.id;
    const token = ++selection;
    reset(d);
    stop();
    player = id && id !== "ball" ? id : null;
    evidence = null;
    follow(same && !!player && following);
    $("rosterView").hidden = !!player;
    $("focus").hidden = !player;
    $("actorLabel").textContent = player
      ? "Credit to " + label(player, current())
      : "Unassigned. Select a player to credit them.";
    $("findFragment").value = "";
    fragments();
    showLinks();
    $("feedback").replaceChildren();
    $("coachAsk").disabled = false;
    if (!player) return;
    const p = current();
    $("shirt").textContent = p.number || (p.ocr ? p.ocr.value + "?" : player);
    $("shirt").className = "badge " + (p.team || "");
    $("playerName").textContent = name(player, p);
    $("playerRole").textContent = [player, p.team || "Unassigned", p.position || p.role].join(" · ");
    $("history").textContent = p.profile ? "History →" : "Save profile";
    $("history").href = p.profile ? "/performance#" + p.profile : "#";
    $("history").onclick = p.profile
      ? null
      : (e) => {
          e.preventDefault();
          $("identity").click();
        };
    $("movement").textContent = "Checking coverage…";
    $("figures").replaceChildren();
    $("moments").replaceChildren();
    for (const key of ["personalExport", "prevMoment", "nextMoment", "highlights"]) $(key).disabled = true;
    if (!same) {
      $("coaching").open = $("advanced").open = false;
      $("coachQuestion").value = "";
    }
    const result = await request("player?id=" + d.id + "&track=" + encodeURIComponent(player));
    if (token !== selection) return;
    if (result.revision !== d.revision)
      throw Error("This replay changed. Reload it to see the latest tracking.");
    evidence = result;
    $("personalExport").disabled = false;
    moments();
    sync();
  }
  function sync() {
    if (!player) return;
    const { index } = state(),
      f = replay.frames[index],
      p = f.points[player],
      fps = replay.fps;
    $("through").textContent = "Through " + time(f.t);
    $("visibility").textContent = p
      ? p.state === "reviewed"
        ? "Reviewed"
        : p.speed != null
          ? p.speed.toFixed(2) + " m/s"
          : "Tracked"
      : "Out of view";
    $("bookmark").textContent = replay.bookmarks[player]?.includes(index) ? "★ Saved" : "☆ Save play";
    $("bookmark").disabled = !p && !replay.bookmarks[player]?.includes(index);
    $("heat").disabled = !f.mapped;
    $("heat").textContent = $("layer").value === "player" ? "Positions" : "Heatmap";
    if (!evidence || $("players").hidden) return;
    const total = evidence.series[index],
      m = stats(total, fps, index + 1);
    const grid = node("div", "", "numbers");
    for (const [k, v] of m.essential) {
      const box = node("div");
      box.append(node("small", k), node("strong", v));
      grid.append(box);
    }
    $("movement").replaceChildren(
      grid,
      node(
        "small",
        total.counts.steps
          ? m.pace[0][1] +
              " tracked · " +
              m.pace[2][1] +
              " average · " +
              (total.counts.sprints || 0) +
              " sprints"
          : !f.mapped
            ? "Calibrate in Review for movement data."
            : "Waiting for consecutive tracked points.",
      ),
    );
    if ($("advanced").open)
      $("figures").replaceChildren(
        node("h3", "Tracked movement"),
        table(m.pace),
        node(
          "small",
          "Time includes the current sample. Speed uses consecutive mapped intervals. A sprint requires ≥7 m/s for 0.6 s.",
        ),
        node("h3", "Pitch distribution"),
        table(m.zones),
        node("small", "Thirds from left to right on the pitch."),
        node("h3", "Reviewed outcomes"),
        table(m.reviewed),
        node(
          "small",
          "Tag a touch, completed pass or incomplete pass in Review. Rates cover reviewed attempts only.",
        ),
        node("h3", "Estimated involvement"),
        table(m.involvement),
        node(
          "small",
          "Proximity suggests control. Missing observations can hide events. Dashes mean unavailable.",
        ),
      );
    for (const b of $("moments").children) b.classList.toggle("current", +b.dataset.frame === index);
  }
  $("advanced").ontoggle = sync;
  $("identity").onclick = async () => {
    pause();
    const id = selection;
    catalog = await request("profiles");
    if (id !== selection) return;
    $("existing").replaceChildren(
      new Option("Create a new profile", ""),
      ...Object.entries(catalog.profiles).map(
        ([key, p]) => new Option(p.name + " · " + p.position + " · " + key.slice(0, 5), key),
      ),
    );
    $("position").replaceChildren(...catalog.positions.map((k) => new Option(k, k)));
    const p = current();
    $("existing").value = p.profile || "";
    $("played").value = p.date || "";
    $("unlink").hidden = !p.profile;
    $("existing").onchange = () => {
      const v = $("existing").value;
      const profile = v === p.profile ? p : catalog.profiles[v] || {};
      $("fullName").value = profile.name || "";
      $("number").value = profile.number ?? (p.ocr && !p.ocr.ambiguous ? p.ocr.value : "");
      $("position").value = profile.position || (p.role === "keeper" ? "Goalkeeper" : "Unspecified");
      $("profileTeam").value = p.team || "";
    };
    $("existing").onchange();
    modal("profileDialog");
  };
  $("profileForm").onsubmit = (e) => {
    e.preventDefault();
    modal();
    change("profile", {
      profile: $("existing").value || null,
      name: $("fullName").value,
      number: $("number").value,
      position: $("position").value,
      team: $("profileTeam").value || null,
      date: $("played").value,
    });
  };
  $("unlink").onclick = () => {
    modal();
    change("unlink");
  };
  $("personalExport").onclick = () => {
    const { index } = state(),
      heat = Array(180).fill(0);
    for (const f of replay.frames.slice(0, index + 1)) {
      const p = f.points[player];
      if (!f.mapped || p?.x == null) continue;
      const col = Math.max(0, Math.min(17, Math.floor((p.x * 18) / 105))),
        row = Math.max(0, Math.min(9, Math.floor((p.y * 10) / 68)));
      heat[row * 18 + col]++;
    }
    report([
      {
        player: current(),
        track: player,
        source: replay.source.name,
        start: replay.source.start,
        fps: replay.fps,
        samples: index + 1,
        heat,
        totals: evidence.series[index],
        bookmarks: (replay.bookmarks[player] || []).filter((i) => i <= index),
        evidence: Object.fromEntries(Object.entries(evidence.evidence).filter(([, i]) => i <= index)),
      },
    ]);
  };
  $("coachForm").onsubmit = async (e) => {
    e.preventDefault();
    pause();
    const id = selection,
      { index } = state(),
      answer = $("feedback");
    $("coachAsk").disabled = true;
    answer.textContent = "Checking player evidence…";
    try {
      const reply = await request("coach", {
        id: replay.id,
        revision: replay.revision,
        frame: index,
        question: $("coachQuestion").value,
        track: player,
        ollama: $("coachModel").checked,
      });
      if (selection !== id) return;
      answer.replaceChildren(
        node("small", reply.provider + " · through " + time(index / replay.fps)),
        node("p", reply.answer),
      );
      for (const item of reply.links)
        answer.append(
          button(time(item.t) + " · " + item.label, () => {
            follow(true);
            $("layer").value = "options";
            jump(item.frame);
          }),
        );
      answer.append(node("small", reply.note));
    } finally {
      if (selection === id) $("coachAsk").disabled = false;
    }
  };
  for (const text of [
    "How did I perform?",
    "Where could I improve my positioning?",
    "Was I providing enough passing options?",
    "How effective were my off-ball movements?",
    "Show me moments when I lost possession",
    "How did I contribute defensively?",
    "What should I work on next?",
  ]) {
    $("suggestions").append(
      button(text, () => {
        $("coachQuestion").value = text;
        $("coachForm").requestSubmit();
      }),
    );
  }
  return { select, sync, followMode, advance, stop, follow, previewId, clearPreview };
}
