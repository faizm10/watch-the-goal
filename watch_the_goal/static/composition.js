// The editor and reel preview share this canvas. Artwork is the exact PNG used by FFmpeg,
// and captions and fades follow the same timing as the export (see recap.py).
const CAPTION_IN = 0.4, CAPTION_EASE = 0.35, CAPTION_HOLD = 4.0, FADE = 0.25;
const layouts = { landscape: [1920, 1080], portrait: [1080, 1920], square: [1080, 1080] };
let shapeForPreview = "landscape";
function outputLayout() {
  if (isInstagram()) return "portrait";
  if (layouts[data.settings.layout]) return data.settings.layout;
  let balance = 0;
  for (const c of reel()) {
    const info = srcById(c.source_id).info;
    balance += clipLen(c) * (info.height > info.width ? 1 : -1);
  }
  return balance > 0 ? "portrait" : "landscape";
}

let lastFrame = "";
let freezeHold = null; // {clipId, at, until} while the finish is held

function smoothstep(t) {
  t = Math.min(1, Math.max(0, t));
  return t * t * (3 - 2 * t);
}
function planOn(c) {
  return !!c && (data.settings.style || "none") !== "none" && (c.plan?.effects || []).some((e) => e.on !== false);
}
function effectOf(c, type) {
  return (c?.plan?.effects || []).find((e) => e.type === type && e.on !== false) || null;
}
function zoomAmount(c) {
  const z = effectOf(c, "zoom");
  if (!z) return 0;
  const rel = (player.currentTime || 0) - c.start;
  const anchor = z.at;
  const now = performance.now();
  const mine = freezeHold && freezeHold.clipId === c.id ? freezeHold : null;
  // The hold and the ease-out after it run on the clock, matching the export.
  // A seek back before the finish clears the hold, and the source-time ease returns.
  if (mine && now < mine.until) return 1;
  if (mine && mine.done) {
    const outMs = ((z.out_dur || 0.4) * 1000) / (Number($("speed")?.value || 1));
    const u = (now - mine.until) / outMs;
    if (u < 1) return 1 - smoothstep(Math.max(0, u));
    return 0;
  }
  if (rel < anchor) {
    const lead = z.in_dur || 0.4;
    if (rel <= anchor - lead) return 0;
    return smoothstep((rel - (anchor - lead)) / lead);
  }
  const t = (rel - anchor) / (z.out_dur || 0.4);
  return 1 - smoothstep(t);
}
function titlePunch(c, into, line) {
  let u = (into - line.at) / 0.3;
  if (freezeHold && freezeHold.clipId === c.id) {
    const base = Number($("speed")?.value || 1);
    const holdMs = ((effectOf(c, "freeze")?.hold || 0) * 1000) / base;
    const elapsed = performance.now() - (freezeHold.until - holdMs);
    if (elapsed > -50 && elapsed < holdMs + 400) u = Math.max(u, elapsed / (300 / base));
  }
  return 0.72 + 0.28 * smoothstep(Math.min(1, Math.max(0, u)));
}
function punchRect(vw, vh, target, scale) {
  scale = Math.min(1.6, Math.max(1, scale));
  const cw = vw / scale, ch = vh / scale;
  const x = Math.min(Math.max(0, (target?.x ?? 0.5) * vw - cw / 2), vw - cw);
  const y = Math.min(Math.max(0, (target?.y ?? 0.5) * vh - ch / 2), vh - ch);
  return [x, y, cw, ch];
}
function syncDirectorRate() {
  const c = clipById(sel.clipId);
  const base = Number($("speed")?.value || 1);
  if (!planOn(c) || loaded.sourceId !== c.source_id) {
    if (Math.abs(player.playbackRate - base) > 0.02) player.playbackRate = base;
    return;
  }
  const rel = player.currentTime - c.start;
  const freeze = effectOf(c, "freeze");
  if (freezeHold && freezeHold.clipId === c.id && performance.now() < freezeHold.until) return;
  if (freeze && !player.paused && rel >= freeze.at - 0.03 && rel < freeze.at + 0.08
      && !(freezeHold && freezeHold.clipId === c.id && freezeHold.done)) {
    player.pause();
    const ms = (freeze.hold * 1000) / base;
    freezeHold = { clipId: c.id, at: freeze.at, until: performance.now() + ms, done: true };
    const token = freezeHold;
    setTimeout(() => {
      if (freezeHold !== token) return;
      player.play().catch(() => {});
    }, ms);
    return;
  }
  let rate = 1;
  const speed = effectOf(c, "speed");
  if (speed && rel >= speed.from && rel < speed.to) rate = Math.min(1, Math.max(0.5, speed.rate || 1));
  const next = base * rate;
  if (Math.abs(player.playbackRate - next) > 0.02) player.playbackRate = next;
}
const images = new Map();
function layer(kind, layout, text) {
  const url = "/api/artwork?" + new URLSearchParams({ kind, layout, text });
  if (!images.has(url)) {
    if (images.size >= 16) images.delete(images.keys().next().value);
    const img = new Image();
    img.onload = () => { lastFrame = ""; };
    img.src = url;
    images.set(url, img);
  }
  return images.get(url);
}

// Match the time on the directed intermediate video that FFmpeg crops and overlays.
function playbackTime(c) {
  const t = player.currentTime - c.start;
  if (!planOn(c)) return t;
  const speed = effectOf(c, "speed"), freeze = effectOf(c, "freeze");
  let elapsed = t;
  if (speed) elapsed += Math.max(0, Math.min(t, speed.to) - Math.max(0, speed.from)) * (1 / speed.rate - 1);
  if (freezeHold?.clipId === c.id && freeze) {
    const left = (freezeHold.until - performance.now()) * Number($("speed").value) / 1000;
    elapsed += Math.max(0, freeze.hold - Math.max(0, left));
  } else if (freeze && t > freeze.at) elapsed += freeze.hold;
  return elapsed;
}

function compose() {
  const canvas = $("composition");
  const c = clipById(sel.clipId);
  const shape = shapeForPreview;
  const recap = hasTitles();
  const directed = planOn(c);
  const show = !!c && (recap || reelQueue || shape === "portrait" || directed);
  canvas.hidden = !show;
  player.style.visibility = show ? "hidden" : "";
  if (!show) { lastFrame = ""; return; }
  const src = srcById(c.source_id);
  const board = src.scoreboard || {};
  const text = [[board.home, board.away].filter(Boolean).join("  /  "), board.score].filter(Boolean).join("    ");
  const card = reelQueue?.intro ? "title" : reelQueue?.outro ? "end" : "";
  const title = card === "title" ? data.settings.title : card === "end" ? data.settings.end_card : "";
  const elapsed = playbackTime(c), span = playedLen(c);
  const actionTitle = isInstagram() && !title && elapsed >= 0 && elapsed < 1.8 && c.id === reel()[0]?.id
    ? data.settings.title : "";
  const caption = recap && !title ? c.caption || "" : "";
  if (!title && player.readyState < 2 && lastFrame) return; // Keep the last picture while scrubbing.
  const now = performance.now();
  const easing = freezeHold && freezeHold.clipId === c.id && now < freezeHold.until + 700;
  const key = [player.currentTime, player.readyState, player.videoWidth, c.id, c.start, c.end, c.crop, c.crop_end, shape, data.settings.template, text, card, title, actionTitle, caption, followClip,
    data.settings.style, freezeHold && freezeHold.until, easing ? Math.floor(now / 40) : "",
    (c.plan?.effects || []).map((e) => e.id + (e.on === false ? "0" : "1")
      + (e.text || "") + (e.scale || "") + (e.target ? `${e.target.x},${e.target.y}` : "")).join(",")].join("|");
  if (key === lastFrame) return;
  lastFrame = key;
  const [ow, oh] = layouts[shape];
  const w = Math.round(ow / 2), h = Math.round(oh / 2);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#101e1a";
  ctx.fillRect(0, 0, w, h);
  if (!title && player.readyState >= 2 && player.videoWidth && loaded.sourceId === c.source_id) {
    const vw = player.videoWidth, vh = player.videoHeight;
    const cover = Math.max(w / vw, h / vh), fit = Math.min(w / vw, h / vh);
    const amount = directed ? zoomAmount(c) : 0;
    const zoom = effectOf(c, "zoom");
    if (shape === "portrait" && c.crop != null) {
      const pan = isInstagram() && c.crop_end != null ? (c.crop_end - c.crop) * smoothstep(elapsed / span) : 0;
      const scale = zoom ? 1 + ((zoom.scale || 1) - 1) * amount : 1;
      const [sx, sy, sw, sh] = punchRect(vw, vh, zoom?.target, scale);
      ctx.drawImage(player, sx, sy, sw, sh, (w - vw * cover) * (c.crop + pan),
        (h - vh * cover) / 2, vw * cover, vh * cover);
    } else if (amount > 0.01 && zoom && !followClip) {
      const scale = 1 + ((zoom.scale || 1) - 1) * amount;
      const [sx, sy, sw, sh] = punchRect(vw, vh, zoom.target, scale);
      const zoomFit = Math.min(w / sw, h / sh);
      const dw = sw * zoomFit, dh = sh * zoomFit;
      ctx.drawImage(player, sx, sy, sw, sh, (w - dw) / 2, (h - dh) / 2, dw, dh);
    } else {
      if (Math.abs(cover - fit) > .001) {
        ctx.filter = 'blur(12px) brightness(.9)';
        ctx.drawImage(player, (w - vw * cover) / 2 - 12, (h - vh * cover) / 2 - 12, vw * cover + 24, vh * cover + 24);
        ctx.filter = 'none';
      }
      ctx.drawImage(player, (w - vw * fit) / 2, (h - vh * fit) / 2, vw * fit, vh * fit);
    }
  }
  if (followClip) return;
  if (title || (recap && text)) {
    const img = layer(card || "board", shape, title || text);
    if (img.complete && img.naturalWidth) ctx.drawImage(img, 0, 0, w, h);
  }
  if (actionTitle) {
    const img = layer("reel-title", shape, actionTitle);
    if (img.complete && img.naturalWidth) ctx.drawImage(img, 0, 0, w, h);
  }
  const line = directed && !title && effectOf(c, "text");
  let into = player.currentTime - c.start;
  if (freezeHold && freezeHold.clipId === c.id && performance.now() < freezeHold.until)
    into = Math.max(into, freezeHold.at);
  if (line && into >= line.at && into <= line.at + (line.dur || 1)) {
    const punch = titlePunch(c, into, line);
    const img = layer("kinetic", shape, line.text);
    ctx.save();
    ctx.translate(w / 2, h / 2);
    ctx.scale(punch, punch);
    if (img.complete && img.naturalWidth) {
      ctx.drawImage(img, -w / 2, -h / 2, w, h);
    } else {
      ctx.font = `600 ${Math.round(h * 0.09)}px sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "rgba(0,0,0,.45)";
      ctx.fillText(line.text, 2, h * 0.12 + 3);
      ctx.fillStyle = "#f4f6ef";
      ctx.fillText(line.text, 0, h * 0.12);
    }
    ctx.restore();
  }
  if (caption && elapsed >= 0) {
    const [a, b] = captionWindow(span);
    const alpha = Math.max(0, Math.min(1, (elapsed - a) / CAPTION_EASE, 1 - (elapsed - b) / CAPTION_EASE));
    const img = layer("caption", shape, caption);
    if (alpha > 0 && img.complete && img.naturalWidth) {
      ctx.globalAlpha = alpha;
      ctx.drawImage(img, -w * 0.04 * Math.max(0, 1 - Math.max(0, into - a) / CAPTION_EASE), 0, w, h);
      ctx.globalAlpha = 1;
    }
  }
  if (recap && reelQueue && !title) { // dip to black at the joins, as exported
    const dark = 1 - Math.min(1, elapsed / FADE, (span - elapsed) / FADE);
    if (dark > 0) { ctx.fillStyle = `rgba(0,0,0,${dark})`; ctx.fillRect(0, 0, w, h); }
  }
}

function captionWindow(len) {
  const a = Math.min(CAPTION_IN, len * 0.2);
  return [a, Math.max(a + CAPTION_EASE, Math.min(len - CAPTION_EASE - 0.2, a + CAPTION_EASE + CAPTION_HOLD))];
}

function openRecap(template) {
  const instagram = template === "instagram";
  $("recap-form").dataset.template = template;
  $("recap-heading").textContent = instagram ? "Instagram Reel" : "Recap";
  $("recap-error").hidden = true;
  $("recap-music-row").hidden = !instagram;
  $("recap-music").value = data.settings.music || "";
  $("recap-title").placeholder = instagram ? "Over the opening action" : "Opening card";
  $("recap-form").querySelector(".primary").textContent = instagram ? "Save details" : "Save recap";
  $("recap-title").value = data.settings.title || "";
  $("recap-end").value = data.settings.end_card || "";
  $("recap-captions").innerHTML = reel().length ? reel().map((c, i) => {
    const s = srcById(c.source_id);
    return `<label class="cap-row" data-clip="${c.id}"><img src="${frameUrl(s.id, Math.min(c.anchor ?? c.start + clipLen(c) / 2, s.info.duration - 0.1), 160)}" alt="Clip ${i + 1}">
      <input maxlength="60" value="${esc(c.caption || "")}" placeholder="Clip ${i + 1} · ${fmt(c.start, false)}" aria-label="Caption for clip ${i + 1}"></label>`;
  }).join("") : `<p class="muted">Keep some clips to caption them.</p>`;
  const pick = $("writer-provider");
  const was = pick.value;
  pick.innerHTML = (data.writers || []).map(w => `<option value="${w.id}">${esc(w.label)}</option>`).join("");
  if (was && pick.querySelector(`[value="${was}"]`)) pick.value = was;
  writerChanged();
  $("recap-sources").innerHTML = data.sources.map(s => {
    const b = s.scoreboard || {};
    return `<fieldset data-sid="${s.id}"><legend>${esc(s.name)}</legend>${[
      ["home", "Team one", 28], ["away", "Team two", 28], ["score", "Score (optional)", 12]
    ].map(([k, label, limit]) => `<label>${label}<input name="${k}" maxlength="${limit}" value="${esc(b[k] || "")}"></label>`).join("")}</fieldset>`;
  }).join("");
  $("recap-dialog").showModal();
}

// Drafting the words. "tags and detection" needs nothing; a provider gets only the text
// facts (teams, score, minutes, tags, detector notes). Sign-ins and keys live in Settings.
function writerChanged() {
  const w = (data.writers || []).find(x => x.id === $("writer-provider").value) || { id: "detection" };
  const ai = w.id !== "detection";
  $("writer-model-row").hidden = !ai;
  $("writer-model").placeholder = w.model || "";
  const note = $("writer-note");
  if (!ai) {
    note.textContent = "Fills the lines from your tags (GOAL, Big save…), the detector's reasons and match minutes. Nothing leaves this machine.";
    return;
  }
  const sent = "Sends only text: team names, score, match minutes, your tags and the detector's notes. Never footage or file names.";
  if (w.ready) {
    const how = w.via === "subscription" ? `your ${w.login} login` : "your API key";
    note.textContent = `Uses ${how}. ${sent}`;
    return;
  }
  note.innerHTML = `${esc(w.label)} isn't set up yet. <button type="button" class="btn small" data-open-settings>Sign in or add a key</button>`;
}

async function writeRecap() {
  const btn = $("writer-btn");
  btn.disabled = true;
  btn.textContent = "Writing…";
  try {
    const out = await api("POST", "/api/reel/draft", {
      provider: $("writer-provider").value, model: $("writer-model").value });
    if (out.title) $("recap-title").value = out.title;
    if (out.end) $("recap-end").value = out.end;
    for (const row of $("recap-captions").querySelectorAll("[data-clip]")) {
      if (row.dataset.clip in out.captions) row.querySelector("input").value = out.captions[row.dataset.clip];
    }
    toast("Draft ready. Review the text before saving.");
  } catch (err) { toast(err.message, true); }
  btn.disabled = false;
  btn.textContent = "Write";
}
