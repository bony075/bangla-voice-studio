"use strict";
// ---- helpers -------------------------------------------------------------------------------
const $ = (s, r = document) => r.querySelector(s);
// Build DOM nodes. Strings always become text, so names and scripts can never inject markup.
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k in el && k !== "list" && k !== "role") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(Infinity).filter(x => x != null && x !== false));
  return el;
}
function toast(msg, bad) {
  const t = h("div", { class: bad ? "err" : "" }, msg);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), bad ? 9000 : 4000);
}
async function api(method, path, body) {
  let url = path;
  const opt = { method };
  if (method === "GET" && body) url += "?" + new URLSearchParams(body);
  else if (body) opt.body = JSON.stringify(body);
  let r;
  try { r = await fetch(url, opt); } catch { throw new Error("The studio is not running any more. Start it again."); }
  const data = await r.json().catch(() => ({ error: "Open the studio from its launcher." }));
  if (!r.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}
const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message, true); } };
async function busy(btn, fn) { btn.disabled = true; try { await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; } }
const clock = s => s == null ? "" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const took = s => s == null ? "" : s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`;
const media = (p, name) => "/media?" + new URLSearchParams(name ? { path: p, name } : { path: p });
const when = t => new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const icon = d => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("viewBox", "0 0 16 16"); const p = document.createElementNS(s.namespaceURI, "path"); p.setAttribute("d", d); s.append(p); return s; };
const PLAY = "M3 1.5v13l11-6.5z", PAUSE = "M3 1.5h3.6v13H3zM9.4 1.5H13v13H9.4z";

let S = {}, leave = [], playing = null;
const refresh = async () => { S = await api("GET", "/api/state"); document.documentElement.dataset.theme = S.theme; };
const engine = id => S.engines.find(e => e.id === id);

function player(path, label, opts = {}) {
  const audio = new Audio(media(path));
  audio.preload = "metadata";
  const btn = h("button", { type: "button", "aria-label": `Play ${label || "audio"}` }, icon(PLAY));
  const cv = h("canvas", { height: 54, role: "slider", tabIndex: 0, "aria-label": `Position in ${label || "audio"}` });
  const time = h("span", { class: "time" }, "0:00");
  let pk = [];
  const draw = () => {
    const w = cv.clientWidth, d = devicePixelRatio || 1;
    if (!w) return;
    cv.width = w * d; cv.height = 54 * d;
    const c = cv.getContext("2d"), css = getComputedStyle(document.documentElement);
    c.scale(d, d);
    const n = Math.floor(w / 3), pos = audio.duration ? audio.currentTime / audio.duration : 0, top = Math.max(...pk, .05);
    for (let i = 0; i < n; i++) {
      const v = Math.max(.04, (pk[Math.floor(i * pk.length / n)] || 0) / top), y = v * 50;
      const t = i / n, dur = audio.duration || 1, sel = opts.range && opts.range();
      c.fillStyle = css.getPropertyValue(i / n < pos ? "--accent" : "--wave");
      c.globalAlpha = sel && (t * dur < sel[0] || t * dur > sel[1]) ? .25 : 1;
      c.fillRect(i * 3, 27 - y / 2, 2, y);
    }
  };
  const tick = () => { time.textContent = `${clock(audio.currentTime)} / ${clock(isFinite(audio.duration) ? audio.duration : 0)}`; draw(); };
  btn.onclick = guard(async () => {
    if (!audio.paused) return audio.pause();
    if (playing && playing !== audio) playing.pause();
    playing = audio;
    const sel = opts.range && opts.range();
    if (sel && (audio.currentTime < sel[0] || audio.currentTime >= sel[1])) audio.currentTime = sel[0];
    await audio.play();
  });
  audio.onplay = () => btn.replaceChildren(icon(PAUSE));
  audio.onpause = () => btn.replaceChildren(icon(PLAY));
  audio.ontimeupdate = () => { const sel = opts.range && opts.range(); if (sel && audio.currentTime > sel[1]) audio.pause(); tick(); };
  audio.onloadedmetadata = () => { tick(); opts.ready && opts.ready(audio.duration); };
  audio.onerror = () => { time.textContent = "cannot play"; };
  cv.onclick = e => { if (audio.duration) { audio.currentTime = e.offsetX / cv.clientWidth * audio.duration; tick(); } };
  cv.onkeydown = e => { const d = { ArrowLeft: -2, ArrowRight: 2 }[e.key]; if (d) { audio.currentTime = Math.max(0, audio.currentTime + d); e.preventDefault(); } };
  const ro = new ResizeObserver(draw); ro.observe(cv);
  leave.push(() => { audio.pause(); ro.disconnect(); });
  api("GET", "/api/peaks", { path }).then(p => { pk = p; draw(); }).catch(() => {});
  const el = h("div", { class: "player" }, label && h("p", { class: "name" }, label), btn, cv, time);
  el.redraw = draw; el.audio = audio;
  return el;
}

// Poll a background task and report through `show(task)`.
async function follow(id, show) {
  for (;;) {
    const t = await api("GET", `/api/tasks/${id}`);
    show && show(t);
    if (t.status === "done") return t.result;
    if (t.status === "failed") throw new Error(t.error);
    if (t.status === "cancelled") throw new Error("Cancelled.");
    await new Promise(r => setTimeout(r, 800));
  }
}
function every(ms, fn) { let on = true; const run = async () => { if (!on) return; try { await fn(); } catch { } if (on) setTimeout(run, ms); }; run(); leave.push(() => { on = false; }); }
async function upload(file) {
  const r = await fetch("/api/upload?" + new URLSearchParams({ name: file.name }), { method: "PUT", body: file });
  const d = await r.json().catch(() => ({ error: "The upload failed." }));
  if (!r.ok) throw new Error(d.error);
  return d.upload;
}
function dropzone(onfiles, { multiple = false, accept = ".wav,.mp3,.flac,.m4a,.ogg,.webm", title = "Drop a recording here", hint = "WAV, MP3, FLAC or M4A" } = {}) {
  const inp = h("input", { type: "file", accept, multiple, hidden: true, onchange: () => { onfiles([...inp.files]); inp.value = ""; } });
  const z = h("div", { class: "drop" }, h("strong", {}, title), hint, h("div", { class: "row", style: "justify-content:center;margin-top:12px" }, h("button", { type: "button", onclick: () => inp.click() }, "Choose file")), inp);
  z.ondragover = e => { e.preventDefault(); z.classList.add("over"); };
  z.ondragleave = () => z.classList.remove("over");
  z.ondrop = e => { e.preventDefault(); z.classList.remove("over"); onfiles([...e.dataTransfer.files]); };
  return z;
}
function micButton(onfile) {
  let rec = null, t0 = 0, timer;
  const b = h("button", { type: "button" }, "Record with microphone");
  b.onclick = guard(async () => {
    if (rec) return rec.stop();
    // Browser voice processing would change the voice being cloned, so it is turned off.
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } })
      .catch(() => { throw new Error("The microphone is not available. Check the browser's microphone permission."); });
    const parts = [];
    rec = new MediaRecorder(stream);
    rec.ondataavailable = e => parts.push(e.data);
    rec.onstop = () => { clearInterval(timer); stream.getTracks().forEach(t => t.stop()); b.textContent = "Record with microphone"; b.classList.remove("danger"); const type = rec.mimeType; rec = null; onfile(new File(parts, "microphone." + (type.includes("ogg") ? "ogg" : "webm"), { type })); };
    rec.start(); t0 = Date.now(); b.classList.add("danger");
    timer = setInterval(() => { b.textContent = `Stop recording (${clock((Date.now() - t0) / 1000)})`; }, 250);
  });
  leave.push(() => rec && rec.stop());
  return b;
}
function analysisView(a) {
  const fact = (k, v) => h("div", {}, h("b", {}, v), k);
  return h("div", {},
    h("div", { class: "facts" }, fact("Recording", { good: "Good", usable: "Usable", poor: "Poor" }[a.verdict]), fact("Speech", a.speech_s + " s"), fact("Voice over noise", Math.round(a.snr_db) + " dB"),
      fact("Clipped", a.clipped_pct + "%"), fact("Highest tone", (a.bandwidth_hz / 1000).toFixed(1) + " kHz")),
    a.issues.length ? h("ul", { class: "notes" }, a.issues.map(([s, m]) => h("li", { class: s }, m))) : h("p", { class: "good" }, "No problems found in this recording."));
}
const field = (label, el, note) => { el.id = el.id || "f" + Math.random().toString(36).slice(2); return h("div", { class: "grow" }, h("label", { htmlFor: el.id }, label), el, note && h("p", { class: "quiet", style: "margin-top:4px" }, note)); };
const select = (opts, value, onchange) => { const s = h("select", { onchange }, opts.map(([v, t, d]) => h("option", { value: v, disabled: d }, t))); if (value != null) s.value = value; return s; };
const check = (text, on) => { const i = h("input", { type: "checkbox", checked: !!on }); const l = h("label", { class: "check" }, i, h("span", {}, text)); l.input = i; return l; };
const head = (t, lead) => [h("h1", lead ? {} : { class: "alone" }, t), ...(lead ? [h("p", { class: "lead" }, lead)] : [])];
const voicePick = (value) => select(S.voices.length ? S.voices.map(v => [v.id, v.name]) : [["", "No voices yet"]], value || sessionStorage.voice || undefined, e => { sessionStorage.voice = e.target.value; });

// Engine, mode and the controls the chosen model really has.
function generatorSettings() {
  const eng = select(S.engines.map(e => [e.id, e.name + (e.installed ? "" : " (not installed)"), !e.installed]), S.engine), mode = select([["auto", `Automatic (${S.modes[S.default_mode]})`], ...Object.entries(S.modes)], "auto");
  const about = h("p", { class: "quiet" }), box = h("div"), vals = {};
  const paint = () => {
    const e = engine(eng.value);
    for (const k in vals) delete vals[k];
    about.replaceChildren(e.summary + " " + (e.commercial_use ? `License: ${e.license}.` : `License: ${e.license}. Personal, non-commercial use only.`) +
      (mode.value === "max" ? (S.checker ? " Each part is checked by a speech recogniser and redone if words are missing." : " Install the speech checker in Model Manager to have every part verified.") : !S.tuning ? " The first time, this computer is measured for about 15 seconds to find its fastest settings." : " Each part is made once, without checking. Use Maximum Quality for important audio; it is several times slower."));
    box.replaceChildren(...e.params.map(p => {
      const out = h("span", { class: "quiet" }, String(p.default)), r = h("input", { type: "range", min: p.low, max: p.high, step: p.step, value: p.default, oninput: () => { vals[p.key] = +r.value; out.textContent = r.value; } });
      return field(p.label, r, h("span", {}, out, " · ", p.help));
    }));
  };
  eng.onchange = paint; mode.onchange = paint; paint();
  const seed = h("input", { type: "number", min: 1, placeholder: "Random" });
  const pause = Object.entries({ sentence: "After a sentence", paragraph: "After a paragraph", clause: "Inside a long sentence" }).map(([k, t]) => [k, t, h("input", { type: "number", min: 0, max: 5, step: .05, value: S.pauses[k] })]);
  const bang = check("Convert Banglish (ami bhalo achi) to Bangla", false);
  return {
    el: h("div", {}, h("div", { class: "row" }, S.engines.filter(e => e.installed).length > 1 && field("Voice model", eng), field("Quality", mode)), about,
      h("details", {}, h("summary", {}, "More settings"), h("h3", {}, "Model controls"), box, h("h3", {}, "Pauses in seconds"), h("p", { class: "quiet" }, "Added when the parts are joined, not by the voice model."), h("div", { class: "row" }, pause.map(([, t, i]) => field(t, i))), field("Seed", seed, "The same seed, text and settings give the same reading."), bang)),
    get: () => ({ engine: eng.value, mode: mode.value, params: { ...vals }, seed: seed.value ? +seed.value : null, pauses: Object.fromEntries(pause.map(([k, , i]) => [k, +i.value])), banglish: bang.input.checked }),
    engine: () => eng.value, onengine: f => eng.addEventListener("change", f),
  };
}
// Script box with a "how it will be read" check.
function scriptBox(rows) {
  const ta = h("textarea", { class: "script", placeholder: "এখানে বাংলা লেখা দিন…", value: sessionStorage.script || "", oninput: () => { sessionStorage.script = ta.value; count(); spoken.hidden = true; used = null; } });
  if (rows) ta.rows = rows;
  const info = h("span", { class: "quiet" }), spoken = h("div", { hidden: true }), edit = h("textarea", { rows: 4, oninput: () => { used = edit.value; } });
  let used = null;
  const count = () => { info.textContent = `${ta.value.trim().length.toLocaleString()} characters`; };
  const btn = h("button", { type: "button" }, "See how it will be read");
  btn.onclick = () => busy(btn, async () => {
    const r = await api("POST", "/api/preview", { text: ta.value, banglish: box.banglish() });
    edit.value = r.text; used = null;
    spoken.replaceChildren(field("Spoken text. Edit anything that should be read differently.", edit), r.changes.length ? h("details", {}, h("summary", {}, `${r.changes.length} changes`), h("ul", { class: "notes" }, r.changes.slice(0, 200).map(([a, b]) => h("li", {}, `${a} → ${b}`)))) : "",
      r.warnings.length ? h("ul", { class: "notes" }, r.warnings.map(w => h("li", { class: "warn" }, w))) : "");
    spoken.hidden = false;
  });
  count();
  const box = { el: h("div", {}, field("Bangla text", ta), h("div", { class: "row space", style: "margin-top:8px" }, info, btn), spoken), banglish: () => false, get: () => used != null ? { text: used, already_spoken: true } : { text: ta.value, already_spoken: false } };
  return box;
}
const STATUS = { queued: "Waiting", running: "Working", done: "Finished", failed: "Failed", cancelled: "Cancelled", interrupted: "Paused" };
function exportRow(id) {
  const rate = select([["128", "128 kbps"], ["192", "192 kbps"], ["320", "320 kbps"]], "192"), level = check("Even out volume", false);
  rate.style.width = "auto"; rate.setAttribute("aria-label", "MP3 bitrate"); level.style.margin = 0;
  return h("div", { class: "row" }, ["wav", "mp3", "flac"].map(f => {
    const b = h("button", { type: "button" }, "Export " + f.toUpperCase());
    b.onclick = () => busy(b, async () => {
      const r = await api("POST", `/api/jobs/${id}/export`, { format: f, bitrate: +rate.value, normalize: level.input.checked });
      const a = h("a", { href: media(r.path, r.path.split(/[\\/]/).pop()), download: "" }); document.body.append(a); a.click(); a.remove();
      toast("Saved to " + r.path);
    });
    return b;
  }), rate, level);
}
// Start a generation and show it. Pressing again while the same text is being made does not make it twice.
async function generate(out, body, opts) {
  const r = await api("POST", "/api/generate", body);
  if (r.job === sessionStorage.job && out.firstChild) return toast("This text is already being made. Its progress is shown below.");
  sessionStorage.job = r.job; out.replaceChildren(jobView(r.job, opts));
}
// Live view of one generation.
function jobView(id, { original, parts } = {}) {
  const el = h("div"), now = h("div"), made = h("div"), shown = new Set(); let last = "";
  const paint = guard(async () => {
    const j = await api("GET", `/api/jobs/${id}`), key = [j.status, j.output, j.duration, j.chunks.map(c => c.status + c.path).join()].join("|");
    if (j.status === "running" || j.status === "queued") {
      last = "";
      if (!made.isConnected) { made.replaceChildren(); shown.clear(); el.replaceChildren(now, made); }
      // Finished sentences can be played while the rest is being made. They are added once, so playback is not interrupted.
      for (const c of j.chunks) if (c.status === "done" && c.path && !shown.has(c.path) && j.chunks.length > 1) {
        if (!shown.size) made.append(h("h3", {}, "Ready so far"));
        shown.add(c.path); made.append(h("div", { class: "part" }, h("p", {}, c.text), player(c.path)));
      }
      const queued = j.status === "queued", left = !queued && j.elapsed > 30 && j.progress > .03 ? j.elapsed * (1 - j.progress) / j.progress : null;
      now.replaceChildren(h("div", { class: "bar", role: "progressbar", "aria-valuenow": Math.round(j.progress * 100) }, h("i", { style: `width:${j.progress * 100}%` })),
        h("div", { class: "row space" }, h("span", {}, queued ? j.waiting : `${Math.round(j.progress * 100)}% · ${j.stage || "starting"}`,
          h("span", { class: "quiet" }, j.elapsed && !queued ? `  ${took(j.elapsed)} so far${left ? `, about ${took(left)} left` : ""}` : ""), queued && j.waiting.startsWith("Waiting") && [" ", h("a", { href: "#history" }, "Show all")]),
          h("button", { type: "button", class: "danger", onclick: guard(() => api("POST", `/api/jobs/${id}/cancel`, {})) }, "Cancel")));
      return;
    }
    if (key === last) return;
    last = key;
    const again = h("button", { type: "button", onclick: guard(async () => { await api("POST", `/api/jobs/${id}/resume`, {}); last = ""; }) }, "Resume");
    const weak = j.chunks.filter(c => c.metrics.cer > .06);
    el.replaceChildren(...[
      j.error && h("p", { class: "bad", style: "white-space:pre-wrap" }, j.error),
      j.status !== "done" && h("div", { class: "row" }, h("span", { class: "tag" }, STATUS[j.status]), again),
      j.output && original && player(original, "Original voice"),
      j.output && player(j.output, original ? "Generated voice" : `${j.title}`),
      j.output && h("p", { class: "quiet" }, `AI-generated · ${clock(j.duration)} of audio in ${took(j.elapsed)} · ${engine(j.engine)?.name || j.engine}`),
      weak.length > 0 && h("p", { class: "warn" }, `Listen closely to part ${weak.map(c => c.position + 1).join(", ")}: the checker heard something different from the text.`),
      j.output && exportRow(id),
      j.chunks.length > 0 && h("details", { open: parts }, h("summary", {}, `${j.chunks.length} part${j.chunks.length > 1 ? "s" : ""}`), j.chunks.map(c => h("div", { class: "part" }, h("p", {}, c.text),
        h("span", { class: "quiet" }, c.metrics.cer != null ? `Words matched ${Math.round(100 * (1 - Math.min(1, c.metrics.cer)))}% · voice similarity ${c.metrics.similarity}` : c.status === "done" ? "Not checked automatically" : "Not finished"),
        c.path && c.status === "done" && player(c.path), j.status !== "running" && c.path && h("button", { type: "button", onclick: guard(async () => { await api("POST", `/api/jobs/${id}/regenerate`, { position: c.position }); last = ""; toast("Making a new take"); }) }, "Redo this part")))),
    ].filter(Boolean));
  });
  every(1000, paint);
  return el;
}

// ---- pages ---------------------------------------------------------------------------------
const pages = {
  dashboard: ["Dashboard", async root => {
    const [jobs, d] = await Promise.all([api("GET", "/api/jobs"), api("GET", "/api/diagnose")]);
    const done = jobs.filter(j => j.status === "done");
    root.append(...head("Dashboard"), h("div", { class: "panel" }, h("div", { class: "facts" }, [["Voices", S.voices.length], ["Generations", done.length], ["Audio made", clock(done.reduce((a, j) => a + (j.duration || 0), 0))], ["Memory free", (d.ram_mb.available / 1024).toFixed(1) + " GB"], ["Disk free", d.disk_free_gb + " GB"]].map(([k, v]) => h("div", {}, h("b", {}, String(v)), k))),
      [...d.problems.map(p => h("p", { class: "bad" }, p)), ...d.advice.map(p => h("p", { class: "warn" }, p))]),
      h("div", { class: "panel" }, h("h2", {}, "Recent"), done.length ? done.slice(0, 5).map(j => player(j.output, `${j.voice_name}: ${j.title}`)) : h("p", { class: "empty" }, "Nothing here yet. Start with ", h("a", { href: "#clone" }, "Voice Cloning"), ".")));
  }],

  clone: ["Voice Cloning", async root => {
    const files = [], list = h("div"), name = h("input", { placeholder: "For example: My voice" }), tr = h("textarea", { rows: 3, placeholder: "Exactly what is said in the recording (optional)" });
    const trim = check("Trim silence and long pauses", true), level = check("Set a steady volume", true), noise = check("Reduce background noise (can dull the voice)", false), ok = check(S.consent, false);
    const a = h("input", { type: "number", min: 0, step: .1, placeholder: "Start" }), b = h("input", { type: "number", min: 0, step: .1, placeholder: "End" });
    const range = () => files[0] ? [+a.value || 0, +b.value || files[0].duration || 1e9] : null;
    const add = guard(async fs => {
      for (const f of fs) {
        const note = h("p", { class: "quiet" }, `Reading ${f.name}…`); list.append(note);
        try {
          const up = await upload(f), r = await api("POST", "/api/inspect", { upload: up }), item = { up, duration: r.info.duration_s }, first = !files.length;
          files.push(item);
          const pl = player(r.path, f.name, first ? { range } : {});
          const card = h("div", {}, pl, analysisView(r.analysis), h("button", { type: "button", onclick: () => { files.splice(files.indexOf(item), 1); card.remove(); modes(); } }, "Remove"));
          if (first) for (const i of [a, b]) i.oninput = pl.redraw;
          list.append(card); modes();
        } finally { note.remove(); }
      }
    });
    const how = h("p", { class: "quiet" });
    const modes = () => { how.textContent = files.length > 1 ? `Cloning method: several recordings. The voice identity is averaged over ${files.length} clips; style and tone come from the first one. Models without this ability use only the first.` : "Cloning method: one recording (zero-shot). Add more clips of the same person to average the voice identity."; };
    modes();
    const save = h("button", { type: "button", class: "main" }, "Save voice");
    save.onclick = () => busy(save, async () => {
      const v = await api("POST", "/api/voices", { name: name.value, uploads: files.map(f => f.up), consent: ok.input.checked, transcript: tr.value, trim: trim.input.checked, normalize: level.input.checked, noise_reduction: noise.input.checked, start: a.value ? +a.value : null, end: b.value ? +b.value : null });
      sessionStorage.voice = v.id; toast(`${v.name} is saved and ready to use.`); await go();
    });
    const left = h("div", { class: "panel" }, h("h2", {}, "Add a voice"), dropzone(add, { multiple: true, title: "Drop a voice recording here", hint: "6 to 15 seconds of one person speaking, in a quiet room" }), h("div", { class: "row", style: "margin-top:12px" }, micButton(f => add([f]))), list, how,
      field("Voice name", name),
      h("details", {}, h("summary", {}, "Prepare the recording"), field("What is said in the recording", tr, "Only some extra voice models need this. BanglaBox does not."), h("p", { class: "quiet" }, "Your original file is always kept unchanged."), h("div", { class: "row" }, field("Start (s)", a), field("End (s)", b)), trim, level, noise), ok, h("div", { style: "margin-top:16px" }, save));

    const pick = voicePick(), ref = h("div"), g = generatorSettings(), sc = scriptBox(), out = h("div"); sc.banglish = () => g.get().banglish;
    const voice = () => S.voices.find(v => v.id === pick.value);
    const showRef = () => { const v = voice(); ref.replaceChildren(...(v ? [player(v.clips[0].original, "Original voice")] : [])); };
    pick.addEventListener("change", showRef); showRef();
    const make = h("button", { type: "button", class: "main", disabled: !S.voices.length }, "Generate speech");
    make.onclick = () => busy(make, () => generate(out, { voice: pick.value, ...sc.get(), ...g.get() }, { original: voice().clips[0].original }));
    if (sessionStorage.job && voice()) out.append(jobView(sessionStorage.job, { original: voice().clips[0].original }));
    root.append(...head("Voice Cloning", "Add a recording of a voice, then have it read any Bangla text. Everything stays on this computer."),
      h("div", { class: "two" }, left, h("div", { class: "panel" }, h("h2", {}, "Speak with a voice"), field("Voice", pick), ref, sc.el, g.el, h("div", { style: "margin:18px 0" }, make), out)));
  }],

  tts: ["Text to Speech", async root => {
    const pick = voicePick(), g = generatorSettings(), sc = scriptBox(14), out = h("div"), title = h("input", { placeholder: "Optional" }); sc.banglish = () => g.get().banglish;
    const open = h("button", { type: "button" }, "Open a text file"), fi = h("input", { type: "file", accept: ".txt", hidden: true, onchange: async () => { const t = $("textarea.script", root); t.value = await fi.files[0].text(); t.dispatchEvent(new Event("input")); fi.value = ""; } }); open.onclick = () => fi.click();
    const make = h("button", { type: "button", class: "main", disabled: !S.voices.length }, "Generate speech");
    make.onclick = () => busy(make, () => generate(out, { voice: pick.value, title: title.value, ...sc.get(), ...g.get() }, { parts: true }));
    if (sessionStorage.job) out.append(jobView(sessionStorage.job, { parts: true }));
    root.append(...head("Text to Speech", "Any length works. Long scripts are split at sentence ends, saved part by part, and can be resumed."),
      h("div", { class: "two" }, h("div", { class: "panel" }, sc.el, h("div", { class: "row", style: "margin-top:10px" }, open, fi)), h("div", {}, h("div", { class: "panel" }, field("Voice", pick), field("Project name", title), g.el, h("div", { style: "margin-top:18px" }, make)), h("div", { class: "panel" }, h("h2", {}, "Result"), out))));
  }],

  library: ["Voice Library", async root => {
    const list = h("div", { class: "cards" });
    root.append(...head("Voice Library"), S.voices.length ? list : h("div", { class: "panel empty" }, "No voices yet. ", h("a", { href: "#clone" }, "Add your first voice")));
    for (const v of S.voices) {
      const name = h("input", { value: v.name }), tr = h("textarea", { rows: 4, value: v.clips[0].transcript }), notes = h("input", { value: v.notes }), msg = h("p", { class: "quiet" });
      const save = h("button", { type: "button" }, "Save changes"), hear = h("button", { type: "button" }, "Write it down for me"), del = h("button", { type: "button", class: "danger" }, "Delete"), more = h("button", { type: "button" }, "Add a clip");
      const noise = check("Reduce background noise", v.options.noise_reduction);
      save.onclick = () => busy(save, async () => { await api("PATCH", `/api/voices/${v.id}`, { name: name.value, transcript: tr.value, notes: notes.value, ...(noise.input.checked !== v.options.noise_reduction ? { options: { noise_reduction: noise.input.checked } } : {}) }); toast("Saved"); await go(); });
      hear.onclick = () => busy(hear, async () => { const { task } = await api("POST", `/api/voices/${v.id}/transcribe`, {}); tr.value = await follow(task, t => { msg.textContent = t.status === "running" ? "Listening… this can take a minute." : ""; }); toast("Check the text against the recording."); });
      del.onclick = () => { if (confirm(`Delete "${v.name}" and its recordings? This cannot be undone.`)) busy(del, async () => { await api("DELETE", `/api/voices/${v.id}`); await go(); }); };
      const fi = h("input", { type: "file", hidden: true, accept: ".wav,.mp3,.flac,.m4a", onchange: () => busy(more, async () => { await api("POST", `/api/voices/${v.id}/clips`, { upload: await upload(fi.files[0]) }); await go(); }) }); more.onclick = () => fi.click();
      list.append(h("div", { class: "panel" }, h("div", { class: "row space" }, h("h2", { style: "margin:0" }, v.name), h("span", { class: "tag " + v.analysis.verdict }, v.analysis.verdict)), v.clips.map((c, i) => player(c.prepared, v.clips.length > 1 ? `Clip ${i + 1}` : "Prepared recording")),
        h("div", { class: "row" }, h("a", { class: "button", href: "#tts", onclick: () => { sessionStorage.voice = v.id; } }, "Use this voice")),
        h("details", {}, h("summary", {}, "Details"), analysisView(v.analysis), field("Name", name), field("What is said", tr), hear, msg, field("Notes", notes), noise, h("p", { class: "quiet" }, `Permission confirmed ${when(v.consent_at)}.`), h("div", { class: "row" }, save, more, fi, del))));
    }
  }],

  compare: ["Audio Comparison", async root => {
    const jobs = (await api("GET", "/api/jobs")).filter(j => j.output), benches = await api("GET", "/api/benchmarks");
    const opts = [...S.voices.map(v => [v.clips[0].original, `Original: ${v.name}`]), ...jobs.map(j => [j.output, `${engine(j.engine)?.name || j.engine}: ${j.title}`])];
    root.append(...head("Audio Comparison", "Play two recordings side by side. Hide the names to judge by ear alone."));
    if (opts.length < 2) return root.append(h("div", { class: "panel empty" }, "Generate some speech first, then compare it here."));
    const A = select(opts, opts[0][0]), B = select(opts, opts[1][0]), blind = check("Hide names and shuffle", false), box = h("div", { class: "two" }), reveal = h("p");
    const paint = () => {
      const label = p => opts.find(o => o[0] === p)[1]; let pair = [A.value, B.value];
      if (blind.input.checked && Math.random() < .5) pair.reverse();
      reveal.replaceChildren(blind.input.checked ? h("button", { type: "button", onclick: () => { reveal.textContent = `A is "${label(pair[0])}". B is "${label(pair[1])}".`; } }, "Show which is which") : "");
      box.replaceChildren(...pair.map((p, i) => h("div", { class: "panel" }, h("h2", {}, "AB"[i]), player(p, blind.input.checked ? null : label(p)))));
    };
    A.onchange = B.onchange = blind.input.onchange = paint; paint();
    root.append(h("div", { class: "panel" }, h("div", { class: "row" }, field("First", A), field("Second", B)), blind), box, reveal, benches.length ? h("p", {}, "To compare models on the same sentences, open ", h("a", { href: "#benchmark" }, "Quality Benchmark"), ".") : "");
  }],

  batch: ["Batch Generation", async root => {
    const pick = voicePick(), g = generatorSettings(), ta = h("textarea", { class: "script", placeholder: "One line becomes one audio file" }), out = h("div");
    const make = h("button", { type: "button", class: "main", disabled: !S.voices.length }, "Generate all");
    make.onclick = () => busy(make, async () => { const r = await api("POST", "/api/batch", { voice: pick.value, lines: ta.value.split("\n"), ...g.get() }); out.replaceChildren(...r.jobs.map((j, i) => h("div", { class: "panel" }, h("h2", {}, `Line ${i + 1}`), jobView(j)))); });
    root.append(...head("Batch Generation", "Each line is generated separately and can be exported on its own."), h("div", { class: "two" }, h("div", { class: "panel" }, field("Lines", ta)), h("div", { class: "panel" }, field("Voice", pick), g.el, h("div", { style: "margin-top:18px" }, make))), out);
  }],

  srt: ["SRT to Speech", async root => {
    const pick = voicePick(), g = generatorSettings(), ta = h("textarea", { class: "script", placeholder: "1\n00:00:01,000 --> 00:00:04,000\nআসসালামু আলাইকুম।" }), out = h("div"); let title = "Subtitles";
    const make = h("button", { type: "button", class: "main", disabled: !S.voices.length }, "Generate voiceover");
    make.onclick = () => busy(make, async () => { const r = await api("POST", "/api/srt", { voice: pick.value, srt: ta.value, title, ...g.get() }); out.replaceChildren(jobView(r.job, { parts: true })); });
    root.append(...head("SRT to Speech", "Every subtitle starts at its own time, ready to lay under a video. A line that runs long moves the next one later instead of talking over it."),
      h("div", { class: "two" }, h("div", { class: "panel" }, dropzone(async f => { title = f[0].name.replace(/\.srt$/i, ""); ta.value = await f[0].text(); }, { accept: ".srt", title: "Drop a subtitle file here", hint: "SRT" }), field("Subtitles", ta)), h("div", { class: "panel" }, field("Voice", pick), g.el, h("div", { style: "margin:18px 0" }, make), out)));
  }],

  editor: ["Audio Editor", async root => {
    const jobs = (await api("GET", "/api/jobs")).filter(j => j.output), src = h("div"), res = h("div"); let cur = null, pl;
    const num = (v, o) => h("input", { type: "number", value: v, step: .1, ...o });
    const st = num(0, { min: 0 }), en = num("", { min: 0 }), gain = num(0), fi = num(0, { min: 0 }), fo = num(0, { min: 0 }), sp = num(1, { min: .5, max: 2, step: .05 }), nm = check("Even out volume", false), tr = check("Shorten long silences", false);
    const set = (c, path, label) => { cur = c; pl = player(path, label, { range: () => [+st.value || 0, +en.value || 1e9], ready: d => { en.value = d.toFixed(2); pl.redraw(); } }); st.value = 0; src.replaceChildren(pl); };
    st.oninput = en.oninput = () => pl && pl.redraw();
    const pick = select([["", "Choose a generation"], ...jobs.map(j => [j.output, `${j.voice_name}: ${j.title}`])], "", () => pick.value && set({ path: pick.value }, pick.value, "Source"));
    const go1 = h("button", { type: "button", class: "main" }, "Save edited copy");
    go1.onclick = () => busy(go1, async () => { if (!cur) throw new Error("Choose some audio first."); const r = await api("POST", "/api/edit", { ...cur, start: +st.value || 0, end: +en.value || null, gain_db: +gain.value, fade_in: +fi.value, fade_out: +fo.value, speed: +sp.value, normalize: nm.input.checked, trim: tr.input.checked }); res.replaceChildren(h("h2", {}, "Edited copy"), player(r.path, `${r.duration_s} s`), h("a", { class: "button", href: media(r.path, "edited.wav") }, "Download WAV")); });
    root.append(...head("Audio Editor", "Edits are saved as a new file. Speed and volume here are ordinary audio processing, not part of the voice model."), h("div", { class: "two" }, h("div", { class: "panel" }, field("Audio", pick), h("p", { class: "quiet", style: "margin:12px 0" }, "or"), dropzone(async f => { const up = await upload(f[0]), i = await api("POST", "/api/inspect", { upload: up }); set({ upload: up }, i.path, f[0].name); }, { title: "Drop an audio file here" }), src),
      h("div", { class: "panel" }, h("div", { class: "row" }, field("Start (s)", st), field("End (s)", en)), h("div", { class: "row" }, field("Fade in (s)", fi), field("Fade out (s)", fo)), h("div", { class: "row" }, field("Volume change (dB)", gain), field("Speed", sp)), nm, tr, h("div", { style: "margin:18px 0" }, go1), res)));
  }],

  history: ["Generation History", async root => {
    const body = h("div"), q = h("input", { placeholder: "Search by text or voice", "aria-label": "Search" }); let seen = null, jobs = [];
    const open = new Set();
    const paint = () => {
      const f = q.value.trim().toLowerCase(), rows = jobs.filter(j => !f || (j.title + j.voice_name).toLowerCase().includes(f));
      body.replaceChildren(...(rows.length ? rows.map(j => { const d = h("details", { class: "panel", open: open.has(j.id) }, h("summary", {}, j.title, h("span", { class: "quiet" }, `  ${j.voice_name} · ${when(j.created)} · ${STATUS[j.status]}${j.duration ? " · " + clock(j.duration) : ""}`)));
        const fill = () => { if (d.open && d.children.length === 1) d.append(jobView(j.id), h("button", { type: "button", class: "danger", style: "margin-top:12px", onclick: guard(async () => { if (confirm("Delete this generation?")) { await api("DELETE", `/api/jobs/${j.id}`); d.remove(); } }) }, "Delete")); d.open ? open.add(j.id) : open.delete(j.id); }; d.ontoggle = fill; return d; }) : [h("div", { class: "panel empty" }, "No generations found.")]));
    };
    q.oninput = paint; root.append(...head("Generation History"), q, h("div", { style: "height:16px" }), body);
    every(3000, async () => { jobs = await api("GET", "/api/jobs"); const k = jobs.map(j => j.id + j.status).join(); if (k !== seen) { seen = k; paint(); } });
  }],

  models: ["Model Manager", async root => {
    const d = await api("GET", "/api/diagnose"), cards = h("div", { class: "cards" });
    const install = (id, b, msg) => busy(b, async () => { const { task } = await api("POST", `/api/models/${id}/install`, {}); try { await follow(task, t => { msg.textContent = t.status === "running" ? `${Math.round(t.progress * 100)}% ${t.message}` : ""; }); toast("Installed"); } finally { await go(); } });
    for (const e of S.engines) {
      const msg = h("p", { class: "quiet" }), hw = d.engines.find(x => x.id === e.id), add = h("button", { type: "button" }, e.installed ? "Repair" : "Install"), ver = h("button", { type: "button" }, "Check files"), rm = h("button", { type: "button", class: "danger" }, "Remove");
      add.onclick = () => { if (e.installed || confirm(`Download about ${(e.download_mb / 1000).toFixed(1)} GB from Hugging Face?`)) install(e.id, add, msg); };
      ver.onclick = () => busy(ver, async () => { const r = await api("POST", `/api/models/${e.id}/verify`, {}); toast(r.ok ? "All files are complete." : r.problems.join("\n"), !r.ok); });
      rm.onclick = () => { if (confirm(`Delete the files of ${e.name}?`)) busy(rm, async () => { await api("POST", `/api/models/${e.id}/remove`, {}); await go(); }); };
      cards.append(h("div", { class: "panel" }, h("div", { class: "row space" }, h("h2", { style: "margin:0" }, e.name), h("span", { class: "tag " + (e.installed ? "good" : "") }, e.installed ? (S.engine === e.id ? "Default" : "Installed") : "Not installed")), h("p", { style: "margin-top:8px" }, e.summary), e.notes && h("p", { class: "quiet" }, e.notes),
        h("div", { class: "facts" }, [["Memory needed", (e.ram_mb / 1024).toFixed(1) + " GB"], ["Output", e.sample_rate / 1000 + " kHz"], ["Download", (e.download_mb / 1000).toFixed(1) + " GB"]].map(([k, v]) => h("div", {}, h("b", {}, v), k))), !hw.enough_ram_now && e.installed && h("p", { class: "warn" }, "Not enough free memory right now. It will run, but slowly."),
        h("p", { class: e.commercial_use ? "quiet" : "warn" }, `License: ${e.license}${e.commercial_use ? "" : ". Not for commercial use."}`), h("p", { class: "path" }, `${e.source} @ ${e.revision.slice(0, 10)}${e.watermark ? ` · watermark: ${e.watermark}` : " · no built-in watermark"}`),
        h("div", { class: "row" }, add, e.installed && ver, e.installed && S.engine !== e.id && h("button", { type: "button", onclick: guard(async () => { await api("POST", "/api/settings", { engine: e.id }); await go(); }) }, "Make default"), e.installed && rm), msg));
    }
    const msg = h("p", { class: "quiet" }), b = h("button", { type: "button" }, S.checker ? "Repair" : "Install"); b.onclick = () => install("checker", b, msg);
    cards.append(h("div", { class: "panel" }, h("div", { class: "row space" }, h("h2", { style: "margin:0" }, "Speech checker"), h("span", { class: "tag " + (S.checker ? "good" : "") }, S.checker ? "Installed" : "Not installed")), h("p", { style: "margin-top:8px" }, "Bangla speech recognition and voice comparison. Used to write down recordings and to catch missing words in Maximum Quality mode."), h("div", { class: "row" }, b), msg));
    root.append(...head("Model Manager", "The internet is used only when you press Install. Generating speech never goes online."), cards);
  }],

  benchmark: ["Quality Benchmark", async root => {
    const pick = voicePick(), eng = S.engines.filter(e => e.installed).map(e => { const c = check(e.name, true); c.id2 = e.id; return c; }), sen = Object.entries(S.sentences).map(([k, t]) => { const c = check(t, ["prose", "emotion", "mixed", "conjuncts"].includes(k)); c.id2 = k; return c; }), msg = h("div"), view = h("div");
    const run = h("button", { type: "button", class: "main", disabled: !S.voices.length }, "Run benchmark"); const on = cs => cs.filter(c => c.input.checked).map(c => c.id2);
    run.onclick = () => busy(run, async () => {
      const { task } = await api("POST", "/api/benchmarks", { voice: pick.value, engines: on(eng), sentences: on(sen) });
      const id = await follow(task, t => msg.replaceChildren(...(t.status === "running" ? [h("div", { class: "bar" }, h("i", { style: `width:${t.progress * 100}%` })), h("div", { class: "row space" }, h("span", {}, t.message), h("button", { type: "button", onclick: () => api("POST", `/api/tasks/${task}/cancel`, {}) }, "Stop"))] : [])));
      await show(id);
    });
    const show = guard(async id => {
      const r = await api("GET", `/api/benchmarks/${id}`), names = check("Hide model names while listening", true), body = h("div"), pct = x => x == null ? "–" : `${Math.round(x * 1000) / 10}%`;
      const paint = () => {
        body.replaceChildren(...Object.entries(r.sentences).map(([k, s]) => {
          let rows = r.samples.filter(x => x.sentence === k && !x.error); if (names.input.checked) rows = rows.map(x => [Math.random(), x]).sort((a, b) => a[0] - b[0]).map(x => x[1]);
          return h("div", { class: "panel" }, h("p", { style: "font-size:17px" }, s.written), rows.map((x, i) => {
            const sc = {}, send = h("button", { type: "button" }, "Save scores"); send.onclick = () => busy(send, async () => { await api("POST", "/api/ratings", { path: x.path, sentence: k, engine: x.engine, scores: sc }); toast("Scores saved"); send.textContent = "Saved"; });
            return h("div", { class: "part" }, player(x.path, names.input.checked ? `Voice ${"ABCDEFGH"[i]}` : engine(x.engine)?.name || x.engine), h("details", {}, h("summary", {}, "Score it from 1 to 5"), h("div", { class: "facts" }, Object.entries(S.criteria).map(([c, t]) => field(t, select([["", "–"], ...[1, 2, 3, 4, 5].map(n => [n, String(n)])], "", e => { if (e.target.value) sc[c] = +e.target.value; else delete sc[c]; })))), send));
          }));
        }));
      };
      names.input.onchange = paint; paint();
      view.replaceChildren(h("div", { class: "panel" }, h("h2", {}, `${r.voice}, ${r.created}`), player(r.reference, "Reference voice"), h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, ["Model", "Text misheard", "Voice similarity", "Time per second of audio", "Memory", "Your score"].map((t, i) => h("th", { class: i ? "num" : "" }, t)))), h("tbody", {}, Object.entries(r.engines).map(([id, e]) => h("tr", {}, h("td", {}, e.name, e.error && h("p", { class: "bad" }, e.error)), h("td", { class: "num" }, pct(e.cer)), h("td", { class: "num" }, e.similarity == null ? "–" : e.similarity.toFixed(2)), h("td", { class: "num" }, e.seconds_per_audio_second ? e.seconds_per_audio_second + " s" : "–"), h("td", { class: "num" }, e.peak_rss_mb ? (e.peak_rss_mb / 1024).toFixed(1) + " GB" : "–"), h("td", { class: "num" }, r.ratings[id]?.weighted != null ? `${r.ratings[id].weighted} / 100` : r.ratings[id] ? "Incomplete" : "Not rated")))))),
        h("p", { class: "quiet", style: "margin-top:10px" }, "Text misheard is the share of letters a speech recogniser heard differently; it makes mistakes of its own. Voice similarity compares voice fingerprints; it is not a percentage. Neither can judge naturalness or accent, so your own scores decide."), names), body);
    });
    const past = await api("GET", "/api/benchmarks");
    root.append(...head("Quality Benchmark", "Every model reads the same sentences in the same voice. Listen, score, and pick the one you prefer."), h("div", { class: "panel" }, field("Voice", pick), h("h3", {}, "Models"), eng, h("details", {}, h("summary", {}, "Sentences"), sen), h("div", { class: "row", style: "margin-top:14px" }, run, past.length > 0 && select([["", "Open an earlier benchmark"], ...past.map(p => [p.id, `${p.voice}, ${p.created}`])], "", e => e.target.value && show(e.target.value))), msg), view);
    if (past.length) show(past[0].id);
  }],

  settings: ["Settings", async root => {
    const [dict, d] = await Promise.all([api("GET", "/api/dictionary"), api("GET", "/api/diagnose")]);
    const seg = h("div", { class: "seg", role: "group", "aria-label": "Theme" }, ["dark", "light"].map(t => h("button", { type: "button", "aria-pressed": String(S.theme === t), onclick: guard(async () => { await api("POST", "/api/settings", { theme: t }); await go(); }) }, t === "dark" ? "Dark" : "Light")));
    const w = h("input", { placeholder: "BRAC" }), s = h("input", { placeholder: "ব্র্যাক" }), add = h("button", { type: "button" }, "Add");
    add.onclick = () => busy(add, async () => { await api("POST", "/api/dictionary", { term: w.value, spoken: s.value }); await go(); });
    root.append(...head("Settings"), h("div", { class: "two" }, h("div", {}, h("div", { class: "panel" }, h("h2", {}, "Appearance"), seg), h("div", { class: "panel" }, h("h2", {}, "Pronunciation dictionary"), h("p", { class: "quiet" }, "Names and words that should always be read your way."), h("div", { class: "row", style: "align-items:end" }, field("Written", w), field("Spoken", s), add), h("table", { style: "margin-top:14px" }, Object.entries(dict).map(([a, b]) => h("tr", {}, h("td", {}, a), h("td", {}, b), h("td", { class: "num" }, h("button", { type: "button", class: "danger", "aria-label": `Delete ${a}`, onclick: guard(async () => { await api("POST", "/api/dictionary/delete", { term: a }); await go(); }) }, "Delete"))))))),
      h("div", { class: "panel" }, h("h2", {}, "This computer"), h("table", {}, [["System", `${d.os}, ${d.arch}`], ["Processor", `${d.cpu.name}, ${d.cpu.cores} cores`], ["Memory", `${(d.ram_mb.available / 1024).toFixed(1)} GB free of ${(d.ram_mb.total / 1024).toFixed(1)} GB`], ["Graphics", d.gpus.map(g => g.name + (!g.cuda ? " (not usable for voice models)" : !d.tuning ? " (NVIDIA)" : d.tuning.device !== "cpu" ? " (used)" : ` (not used: ${d.tuning.card_problem || (d.tuning.safer ? "the voice engine crashed with it" : "the processor was faster")})`)).join(", ") || "None"], ["Speed settings", !d.tuning ? "Measured at the first generation" : `${d.tuning.device === "cpu" ? "" : d.tuning.text_on === "card" ? "Everything on the graphics card, " : "Text on the processor and sound on the graphics card at the same time, "}${d.tuning.batch} sentence${d.tuning.batch > 1 ? "s" : ""} at once, ${d.tuning.text_threads || d.tuning.audio_threads} threads, ${S.modes[d.default_mode]} quality by default${d.tuning.safer > 1 ? " (compatibility mode: the faster library does not run on this computer)" : ""}`], ["Disk", `${d.disk_free_gb} GB free`], ["FFmpeg", d.ffmpeg || "Missing"]].map(([k, v]) => h("tr", {}, h("th", {}, k), h("td", {}, v)))), d.tuning && h("button", { type: "button", style: "margin-top:10px", onclick: guard(async () => { await api("POST", "/api/settings", { measure_again: true }); toast("This computer will be measured again at the next generation."); await go(); }) }, "Measure speed again"), [...d.problems, ...d.advice].map(p => h("p", { class: "warn", style: "margin-top:10px" }, p)), h("h3", {}, "Your library"), h("p", { class: "path" }, S.data_dir), h("p", { class: "quiet" }, "Recordings and generated audio are stored only in this folder."))));
  }],
};

// ---- navigation ----------------------------------------------------------------------------
const MAIN = ["clone", "library", "history", "settings"];
async function go() {
  const id = location.hash.slice(1) in pages ? location.hash.slice(1) : "clone";
  leave.splice(0).forEach(f => f());
  const link = k => h("a", { href: "#" + k, "aria-current": k === id ? "page" : null }, pages[k][0]), extra = Object.keys(pages).filter(k => !MAIN.includes(k));
  $("#links").replaceChildren(...MAIN.map(link), h("details", { open: extra.includes(id) }, h("summary", {}, "More tools"), extra.map(link)));
  const root = h("div"), page = $("#page");
  try { await refresh(); page.replaceChildren(root); await pages[id][1](root); } catch (e) { page.replaceChildren(h("div", { class: "panel bad" }, e.message)); }
  document.title = pages[id][0] + " – Bangla Voice Studio";
}
addEventListener("hashchange", () => { go(); $("#page").focus(); scrollTo(0, 0); });
go();
setInterval(async () => { try { const jobs = await api("GET", "/api/jobs"), n = s => jobs.filter(j => j.status === s).length, now = n("running"), next = n("queued"); $("#active").textContent = [now && `${now} generation${now > 1 ? "s" : ""} in progress`, next && `${next} waiting`].filter(Boolean).join(", ") || "Works offline"; } catch { $("#active").textContent = "Studio stopped"; } }, 4000);
