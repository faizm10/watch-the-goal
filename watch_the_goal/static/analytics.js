"use strict";

// Derived from the same snapshot and playback clock as the editor. Only filters are local.
const decisions = { all: "All", kept: "In reel", candidate: "Suggested", skipped: "Skipped" };

function clipLabels(c) {
  const s = srcById(c.source_id);
  const answer = callFor(c)?.label || s.feedback?.find(f => f.clip_id === c.id)?.identify;
  if (answer) return { labels: [answer], by: "Your call" };
  const tags = suggestTags(c);
  return tags.length ? { labels: tags, by: "Detected" } : { labels: ["untagged"], by: "" };
}

function labelName(label) {
  const text = CALL_TEXT[label] || label;
  return text[0].toUpperCase() + text.slice(1);
}

function renderAnalytics() {
  const { items, intro, end, total } = reelTiming();
  const sourceTime = items.reduce((sum, c) => sum + clipLen(c), 0);
  $("analytics-time").textContent = fmtDur(total);
  $("analytics-summary").textContent = items.length
    ? [items.length + (items.length === 1 ? " clip" : " clips"), fmtDur(sourceTime) + " of footage",
      total - sourceTime - intro - end > .05 ? "+" + fmtDur(total - sourceTime - intro - end) + " effects" : "",
      intro + end ? "+" + fmtDur(intro + end) + " cards" : ""].filter(Boolean).join(" · ")
    : "Keep a clip to see the pace of your reel.";

  let at = intro;
  const card = (title, length) => length ? `<span style="flex:${length}" title="${title} · ${length}s">${title}</span>` : "";
  const strip = $("analytics-strip");
  strip.hidden = !items.length;
  strip.innerHTML = card("Title", intro) + items.map((c, i) => {
    const length = playedLen(c), s = srcById(c.source_id);
    const detail = `${fmt(at)}–${fmt(at + length)} · ${s.name} · ${fmtDur(length)}`;
    at += length;
    const frame = Math.min(c.end - .05, Math.max(c.start, eventTime(c) ?? c.start + clipLen(c) / 2));
    return `<button data-jump="${c.id}" style="flex:${length}" aria-label="Edit clip ${i+1}, ${esc(detail)}" data-detail="${esc(detail)}">
      <img alt="" src="${frameUrl(s.id, frame)}"><b>${i+1}</b></button>`;
  }).join("") + card("End", end);
  $("analytics-tip").textContent = items.length ? "Select a frame to edit that clip." : "";

  const source = $("analytics-source");
  const previous = source.value;
  source.innerHTML = '<option value="">All recordings</option>' + data.sources.map(s =>
    `<option value="${s.id}">${esc(s.name)}</option>`).join("");
  if (srcById(previous)) source.value = previous;
  renderBreakdown();
}

function renderBreakdown() {
  const source = $("analytics-source").value;
  const clips = data.clips.filter(c => !source || c.source_id === source);
  const status = $("analytics-status").querySelector('[aria-pressed="true"]').dataset.status;
  for (const button of $("analytics-status").children) {
    const key = button.dataset.status;
    const count = key === "all" ? clips.length : clips.filter(c => c.status === key).length;
    button.innerHTML = `${decisions[key]} <b>${count}</b>`;
  }
  const matching = clips.filter(c => status === "all" || c.status === status)
    .map(c => ({ c, ...clipLabels(c) }));
  const tags = $("analytics-tag"), previous = tags.value;
  const counts = new Map();
  for (const { labels } of matching) for (const label of labels) counts.set(label, (counts.get(label) || 0) + 1);
  tags.innerHTML = '<option value="">All tags</option>' + [...counts].sort(([a], [b]) => a.localeCompare(b))
    .map(([tag, n]) => `<option value="${esc(tag)}">${esc(labelName(tag))} (${n})</option>`).join("");
  if (counts.has(previous)) tags.value = previous;
  const rows = matching.filter(row => !tags.value || row.labels.includes(tags.value));
  const longest = rows.reduce((max, {c}) => Math.max(max, playedLen(c)), 1);
  const seconds = rows.reduce((sum, {c}) => sum + playedLen(c), 0);
  $("analytics-count").textContent = rows.length
    ? `${rows.length} ${rows.length === 1 ? "clip" : "clips"} · ${fmtDur(seconds)} · ${fmtDur(seconds / rows.length)} average`
    : "No clips";
  $("analytics-list").innerHTML = rows.length ? rows.map(({ c, labels, by }) => {
    const name = srcById(c.source_id).name;
    const origin = c.origin === "short-clip" ? "Phone clip" : c.origin === "manual" ? "Manual clip" : "Suggestion";
    return `<button data-jump="${c.id}" data-state="${c.status}" title="Edit ${esc(name)} at ${fmt(c.start)}">
      <span><strong>${esc(labels.map(labelName).join(" · "))}</strong><small>${esc(by || origin)}</small></span>
      <span class="analytics-source"><strong>${esc(name)}</strong><small>${fmt(c.start)}–${fmt(c.end)}</small></span>
      <span class="analytics-state">${decisions[c.status]}</span>
      <span class="analytics-span"><i style="width:${100 * playedLen(c) / longest}%"></i></span>
      <span class="mono">${fmtDur(playedLen(c))}</span><span aria-hidden="true">↗</span>
    </button>`;
  }).join("") : `<p class="muted">${data.sources.length ? "No matching clips. Try another filter or add a clip in the editor." : "Add videos to explore clips and suggestions."}</p>`;
}

function wireAnalytics() {
  const dialog = $("analytics"), strip = $("analytics-strip");
  $("analytics-btn").onclick = () => {
    stopReel();
    player.pause();
    renderAnalytics();
    dialog.showModal();
  };
  $("analytics-close").onclick = () => dialog.close();
  $("analytics-source").onchange = $("analytics-tag").onchange = renderBreakdown;
  $("analytics-status").onclick = e => {
    const button = e.target.closest("[data-status]");
    if (!button) return;
    for (const b of $("analytics-status").children) b.setAttribute("aria-pressed", String(b === button));
    renderBreakdown();
  };
  dialog.addEventListener("click", e => {
    const jump = e.target.closest("[data-jump]");
    if (!jump) return;
    dialog.close();
    editClip(jump.dataset.jump);
  });
  strip.onpointerover = strip.onfocusin = e => {
    const button = e.target.closest("[data-detail]");
    if (button) $("analytics-tip").textContent = button.dataset.detail;
  };
  strip.onpointerleave = strip.onfocusout = () => {
    $("analytics-tip").textContent = "Select a frame to edit that clip.";
  };
}
