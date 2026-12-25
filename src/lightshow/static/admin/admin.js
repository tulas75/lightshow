/**
 * The admin page: log in, plan shows, arm the show and start it while the admin's own music file
 * plays at T0 on the server clock.
 *
 * Plain ES module, no build step and no dependencies. The clock maths and the ping constants are
 * imported from the fan player (`/player.js`), so the admin page and the phones estimate the same
 * offset; `player.js` does nothing on import when the fan page's Join button is absent.
 */

import { estimateOffset, MAX_SAMPLES, PING_COUNT, PING_INTERVAL_MS, PING_SPACING_MS } from "/player.js";

/** Blocks JSON offered for a brand new show. */
const EXAMPLE_BLOCKS = [{ start_bar: 1, bars: 4, effect: { type: "on" } }];
/** How often the connected-fan count is refreshed while logged in. */
const FANS_POLL_MS = 2000;
/** Delay before the admin page reopens the live WebSocket after a drop. */
const RECONNECT_MS = 3000;

// --- Small helpers ------------------------------------------------------------------------------

/** Log a non-fatal problem; handlers never alert or throw at the user. */
function warn(error) {
  console.warn("lightshow admin:", error);
}

/**
 * Look up an element by id.
 *
 * @param {string} id the element id
 * @returns {HTMLElement | null} the element, if the page has it
 */
function byId(id) {
  return document.getElementById(id);
}

/**
 * Set the text of an element when it changed.
 *
 * @param {string} id the element id
 * @param {string} text the text to show
 */
function setText(id, text) {
  const node = byId(id);
  if (node && node.textContent !== text) node.textContent = text;
}

/**
 * Set the value of an input or textarea.
 *
 * @param {string} id the element id
 * @param {string | number} value the value to show
 */
function setValue(id, value) {
  const node = byId(id);
  if (node instanceof HTMLInputElement || node instanceof HTMLTextAreaElement) {
    node.value = String(value);
  }
}

/**
 * Read the value of an input or textarea.
 *
 * @param {string} id the element id
 * @returns {string} the value, or the empty string when the element is missing
 */
function valueOf(id) {
  const node = byId(id);
  return node instanceof HTMLInputElement || node instanceof HTMLTextAreaElement
    ? node.value
    : "";
}

/**
 * Turn an error body's `detail` into text: a compiler message is already a string, a FastAPI
 * validation error is a list of `{msg}` items.
 *
 * @param {unknown} detail the `detail` field of an error body
 * @returns {string} the message to show
 */
function detailText(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === "object" && "msg" in item && typeof item.msg === "string") {
          return item.msg;
        }
        return String(item);
      })
      .join("; ");
  }
  return "";
}

/**
 * Read the `detail` of a failed response.
 *
 * @param {Response} response the failed response
 * @returns {Promise<string>} the message to show
 */
async function errorDetail(response) {
  try {
    const body = await response.json();
    const text = detailText(body?.detail);
    if (text !== "") return text;
  } catch (error) {
    warn(error);
  }
  return `request failed (${response.status})`;
}

/**
 * Milliseconds as seconds without trailing zeros: 4000 → "4", 1500 → "1.5".
 *
 * @param {number} ms a duration in milliseconds
 * @returns {string} the duration in seconds
 */
function formatSeconds(ms) {
  return String(Math.round(ms / 100) / 10);
}

// --- Page state ---------------------------------------------------------------------------------

/** Whether the admin is logged in; the fan count is only polled then. */
let loggedIn = false;
/** The id of the show in the editor, or null while the editor holds an unsaved new show. */
let editingId = null;

/** The live state from the newest `state` frame ("idle", "armed", "starting", "running"). */
let liveState = "idle";
/** The name of the armed show from the newest `state` frame, if any. */
let armedName = null;
/** The T0 of the start the music was scheduled for, so a repeated frame cannot reschedule it. */
let scheduledT0 = null;
/** The pending timer that starts the music at T0, or null when none is pending. */
let startTimer = null;
/** Whether the admin picked a local music file. */
let trackLoaded = false;
/** The object URL of the picked track, revoked when the track changes. */
let trackUrl = null;

// --- HTTP ---------------------------------------------------------------------------------------

/**
 * Fetch an admin API path; any 401 sends the page back to the login form.
 *
 * @param {string} path the request path
 * @param {RequestInit} [options] extra fetch options
 * @returns {Promise<Response | null>} the response, or null when unauthenticated or offline
 */
async function adminFetch(path, options = {}) {
  let response;
  try {
    response = await fetch(path, { credentials: "same-origin", ...options });
  } catch (error) {
    warn(error);
    return null;
  }
  if (response.status === 401) {
    showLogin();
    return null;
  }
  return response;
}

// --- Login --------------------------------------------------------------------------------------

/** Show the login form and hide the app container. */
function showLogin() {
  loggedIn = false;
  const form = byId("login");
  if (form) form.hidden = false;
  const app = byId("app");
  if (app) app.hidden = true;
  setText("whoami", "");
}

/**
 * Show the app container for the logged-in admin, hide the login form and load the show list.
 *
 * @param {string} username the admin's name, if known
 */
async function enterApp(username) {
  loggedIn = true;
  const form = byId("login");
  if (form) form.hidden = true;
  const app = byId("app");
  if (app) app.hidden = false;
  if (username) setText("whoami", username);
  // The canvases have no size while the app is hidden, so they are painted only now.
  drawScores();
  await loadShows();
  await refreshFans();
}

/** Ask `/api/admin/me` on load: 200 enters the app, anything else shows the login form. */
async function checkSession() {
  let response;
  try {
    response = await fetch("/api/admin/me", { credentials: "same-origin" });
  } catch (error) {
    warn(error);
    showLogin();
    return;
  }
  if (response.status === 200) {
    let username = "";
    try {
      const body = await response.json();
      if (typeof body?.username === "string") username = body.username;
    } catch (error) {
      warn(error);
    }
    await enterApp(username);
    return;
  }
  showLogin();
}

/**
 * Submit the login form.
 *
 * @param {SubmitEvent} event the form submit event
 */
async function login(event) {
  event.preventDefault();
  const username = valueOf("login-username");
  const password = valueOf("login-password");
  setText("login-status", "logging in…");
  let response;
  try {
    response = await fetch("/api/admin/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
  } catch (error) {
    warn(error);
    setText("login-status", "could not reach the server");
    return;
  }
  if (response.status === 204) {
    setText("login-status", "");
    setValue("login-password", "");
    await enterApp(username);
    return;
  }
  if (response.status === 401) {
    setText("login-status", "invalid credentials");
    return;
  }
  setText("login-status", await errorDetail(response));
}

/** Log out: clear the session cookie on the server and show the login form again. */
async function logout() {
  try {
    await fetch("/api/admin/logout", { method: "POST", credentials: "same-origin" });
  } catch (error) {
    warn(error);
  }
  showLogin();
}

// --- Shows --------------------------------------------------------------------------------------

/** Fetch the show list and render it. */
async function loadShows() {
  const response = await adminFetch("/api/admin/shows/");
  if (response === null) return;
  if (!response.ok) {
    warn(`could not load shows (${response.status})`);
    return;
  }
  let shows;
  try {
    shows = await response.json();
  } catch (error) {
    warn(error);
    return;
  }
  renderShows(Array.isArray(shows) ? shows : []);
}

/**
 * Render the show rows: name, BPM, block count, duration and the Edit / Delete / Arm buttons.
 *
 * @param {Array<{id: number, name: string, bpm: number, blocks: number, duration_ms: number}>} shows
 */
function renderShows(shows) {
  const list = byId("show-list");
  if (list === null) return;
  list.replaceChildren();
  if (shows.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No shows yet. Write one in the editor and save it.";
    list.append(empty);
    return;
  }
  for (const show of shows) {
    const item = document.createElement("li");
    const label = document.createElement("span");
    label.className = "show-summary";
    const name = document.createElement("strong");
    name.textContent = show.name;
    label.append(
      name,
      `${show.bpm} BPM, ${show.blocks} blocks, ${formatSeconds(show.duration_ms)} s`,
    );
    item.append(label);

    const edit = document.createElement("button");
    edit.type = "button";
    edit.textContent = "Edit";
    edit.addEventListener("click", () => {
      openShow(show.id).catch(warn);
    });

    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Delete";
    remove.addEventListener("click", () => {
      deleteShow(show.id, show.name).catch(warn);
    });

    const arm = document.createElement("button");
    arm.type = "button";
    arm.textContent = "Arm";
    arm.className = "arm";
    arm.addEventListener("click", () => {
      armShow(show.id).catch(warn);
    });

    item.append(arm, edit, remove);
    list.append(item);
  }
}

/** Put the editor into the "new show" state with the example blocks. */
function newShow() {
  editingId = null;
  setValue("show-name", "");
  setValue("show-bpm", 120);
  setValue("show-beats-per-bar", 4);
  setValue("show-blocks", JSON.stringify(EXAMPLE_BLOCKS, null, 2));
  setText("editor-message", "new show");
  drawEditorScore();
}

/**
 * Load a stored show into the editor.
 *
 * @param {number} id the show id
 */
async function openShow(id) {
  const response = await adminFetch(`/api/admin/shows/${id}`);
  if (response === null) return;
  if (!response.ok) {
    setText("editor-message", await errorDetail(response));
    return;
  }
  let body;
  try {
    body = await response.json();
  } catch (error) {
    warn(error);
    return;
  }
  const show = body?.show ?? {};
  editingId = typeof body?.id === "number" ? body.id : id;
  setValue("show-name", typeof show.name === "string" ? show.name : "");
  setValue("show-bpm", typeof show.bpm === "number" ? show.bpm : 120);
  setValue(
    "show-beats-per-bar",
    typeof show.beats_per_bar === "number" ? show.beats_per_bar : 4,
  );
  setValue("show-blocks", JSON.stringify(show.blocks ?? [], null, 2));
  setText("editor-message", `editing show ${editingId}`);
  drawEditorScore();
  byId("editor")?.scrollIntoView({ block: "start" });
}

/** Parse the blocks textarea locally; null when it is not valid JSON (message shown instead). */
function parseBlocks() {
  try {
    return JSON.parse(valueOf("show-blocks"));
  } catch (error) {
    setText("editor-message", `blocks must be valid JSON: ${error.message}`);
    return null;
  }
}

/** Save the editor: POST for a new show, PUT for an existing one; errors keep the text visible. */
async function saveShow() {
  const blocks = parseBlocks();
  if (blocks === null) return;
  const payload = {
    name: valueOf("show-name").trim(),
    bpm: Number(valueOf("show-bpm")),
    beats_per_bar: Number(valueOf("show-beats-per-bar")),
    blocks,
  };
  const creating = editingId === null;
  const path = creating ? "/api/admin/shows/" : `/api/admin/shows/${editingId}`;
  const response = await adminFetch(path, {
    method: creating ? "POST" : "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (response === null) return;
  if (response.ok) {
    try {
      const body = await response.json();
      if (typeof body?.id === "number") editingId = body.id;
    } catch (error) {
      warn(error);
    }
    setText("editor-message", "saved");
    await loadShows();
    return;
  }
  setText("editor-message", await errorDetail(response));
  await loadShows();
}

/**
 * Delete a show after confirming.
 *
 * @param {number} id the show id
 * @param {string} name the show name, for the confirmation prompt
 */
async function deleteShow(id, name) {
  if (!confirm(`Delete show "${name}"?`)) return;
  const response = await adminFetch(`/api/admin/shows/${id}`, { method: "DELETE" });
  if (response === null) return;
  if (!response.ok) {
    setText("editor-message", await errorDetail(response));
    return;
  }
  if (editingId === id) newShow();
  await loadShows();
}

/** Preview the saved show's compiled timeline: cue count and duration, or the compiler error. */
async function previewShow() {
  if (editingId === null) {
    setText("editor-message", "save first");
    return;
  }
  const response = await adminFetch(`/api/admin/shows/${editingId}/timeline`);
  if (response === null) return;
  if (!response.ok) {
    setText("editor-message", await errorDetail(response));
    return;
  }
  let timeline;
  try {
    timeline = await response.json();
  } catch (error) {
    warn(error);
    return;
  }
  const cues = Array.isArray(timeline?.cues) ? timeline.cues.length : 0;
  const duration = typeof timeline?.duration_ms === "number" ? timeline.duration_ms : 0;
  setText("editor-message", `${cues} cues, ${formatSeconds(duration)} s`);
}

// --- Score strips -------------------------------------------------------------------------------

/**
 * Paint a show as a strip of light: bright where the phones are on, dark where they are off.
 *
 * @param {string} id the canvas id
 * @param {Array<[number, number]>} lit the lit spans, in any one unit
 * @param {number} total the length of the show in the same unit
 * @param {number | null} position the playhead in the same unit, or null for none
 */
function paintScore(id, lit, total, position = null) {
  const canvas = byId(id);
  if (!(canvas instanceof HTMLCanvasElement) || canvas.clientWidth === 0) return;
  const scale = window.devicePixelRatio || 1;
  const width = Math.round(canvas.clientWidth * scale);
  const height = Math.round(canvas.clientHeight * scale);
  // Assigning the size also clears the canvas.
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (context === null || !(total > 0)) return;
  context.fillStyle = "#fff1c2";
  for (const [from, to] of lit) {
    context.fillRect((from / total) * width, 0, ((to - from) / total) * width, height);
  }
  if (position === null) return;
  const x = Math.min(1, Math.max(0, position / total)) * width;
  context.fillStyle = "rgb(8 20 65 / 72%)";
  context.fillRect(0, 0, x, height);
  context.fillStyle = "#ff7a6b";
  context.fillRect(x - scale, 0, 2 * scale, height);
}

/** Paint the armed show from its compiled cues, with a playhead while it runs. */
function drawLiveScore() {
  const lit = [];
  liveCues.forEach((cue, index) => {
    if (cue.on) lit.push([cue.t_ms, liveCues[index + 1]?.t_ms ?? showDurationMs ?? cue.t_ms]);
  });
  const position = showT0 === null ? null : Date.now() + offsetMs - showT0;
  paintScore("live-score", lit, showDurationMs ?? 0, position);
}

/** Sketch the blocks being typed, in bars; the server's compiler stays the judge of the show. */
function drawEditorScore() {
  let blocks;
  try {
    blocks = JSON.parse(valueOf("show-blocks"));
  } catch {
    return; // Half-typed JSON: keep the last picture.
  }
  if (!Array.isArray(blocks)) return;
  const beats = Number(valueOf("show-beats-per-bar"));
  const barSeconds = (60 / Number(valueOf("show-bpm"))) * beats;
  const lit = [];
  let total = 0;
  for (const block of blocks) {
    const from = Number(block?.start_bar) - 1;
    const bars = Number(block?.bars);
    // Bounds the drawing work whatever is typed.
    if (!(from >= 0 && bars > 0 && from + bars <= 2000)) continue;
    total = Math.max(total, from + bars);
    const { type, duty = 0.5, rate_hz: rate } = block.effect ?? {};
    if (type === "on") lit.push([from, from + bars]);
    const period = type === "pulse" ? 1 / beats : type === "strobe" ? 1 / (rate * barSeconds) : 0;
    if (!(period >= 0.01)) continue;
    const share = type === "pulse" ? duty : 0.5;
    for (let at = from; at < from + bars - 1e-6; at += period) lit.push([at, at + period * share]);
  }
  paintScore("editor-score", lit, total);
}

/** Repaint both strips, after a resize or when the app becomes visible. */
function drawScores() {
  drawLiveScore();
  drawEditorScore();
}

// --- Live state ---------------------------------------------------------------------------------

/** The live WebSocket, or null while disconnected. */
let socket = null;
/** The pending reconnect timer, or null when none is scheduled. */
let reconnectTimer = null;
/** The ping timers of the current socket. */
const pingTimers = new Set();
/** Server clock minus admin clock, in milliseconds; kept when a new estimate is unusable. */
let offsetMs = 0;
/** The round-trip time of the last usable clock estimate, in milliseconds. */
let rttMs = null;
/** The most recent ping/pong samples, at most `MAX_SAMPLES`. */
let samples = [];
/** Whether a usable clock estimate has been made since the page loaded. */
let clockSynced = false;

/** Update `#clock` with the current offset estimate. */
function renderClock() {
  if (!clockSynced || rttMs === null) {
    setText("clock", "clock: not synced");
    return;
  }
  const sign = offsetMs >= 0 ? "+" : "";
  setText("clock", `clock: ${sign}${Math.round(offsetMs)} ms (rtt ${Math.round(rttMs)} ms)`);
}

/** T0 of the show being played, or null; the ticker derives the state from it. */
let showT0 = null;
/** Length of the armed timeline in milliseconds, or null when nothing is armed. */
let showDurationMs = null;
/** The cues of the armed timeline, for the score strip. */
let liveCues = [];
/** How often the countdown and the derived state are refreshed, in milliseconds. */
const TICK_MS = 200;

/**
 * Refresh the countdown / elapsed time and move the state on at T0 and at the end of the show.
 * The server broadcasts nothing at those moments, so without this the page would stay on
 * "starting" and keep Start disabled after the show ends.
 */
function tick() {
  if (showT0 === null) return;
  const now = Date.now() + offsetMs;
  const duration = showDurationMs ?? 0;
  if (now < showT0) {
    liveState = "starting";
    setText("countdown", `starts in ${formatSeconds(showT0 - now)} s`);
  } else if (now < showT0 + duration) {
    liveState = "running";
    setText("countdown", `${formatSeconds(now - showT0)} s / ${formatSeconds(duration)} s`);
  } else {
    liveState = "armed";
    showT0 = null;
    setText("countdown", "finished");
  }
  renderLive();
  drawLiveScore();
}

/** Update the live panel and the Start button from the newest state. */
function renderLive() {
  setText("armed-show", armedName ?? "No show armed");
  setText("live-state", liveState);
  document.body.dataset.live = liveState;
  const start = byId("start");
  if (start instanceof HTMLButtonElement) {
    start.disabled = !(liveState === "armed" && trackLoaded);
  }
}

/**
 * Show a message beside the live panel.
 *
 * @param {string} text the message to show
 */
function setLiveMessage(text) {
  setText("live-message", text);
}

// --- Music --------------------------------------------------------------------------------------

/** Cancel the pending "play at T0" timer. */
function clearStartTimer() {
  if (startTimer !== null) {
    clearTimeout(startTimer);
    startTimer = null;
  }
}

/** Pause the local music and cancel a pending start. */
function stopMusic() {
  clearStartTimer();
  const audio = byId("audio");
  if (audio instanceof HTMLAudioElement) {
    try {
      audio.pause();
    } catch (error) {
      warn(error);
    }
  }
}

/**
 * Play the track silently for an instant inside the Start tap. Phone browsers only let a page
 * start sound later, at T0, on an audio element that a tap has already played.
 */
async function unlockAudio() {
  const audio = byId("audio");
  if (!(audio instanceof HTMLAudioElement) || !audio.paused) return;
  audio.muted = true;
  try {
    await audio.play();
    // Past T0 already (a very slow phone): the real playback owns the element now.
    if (liveState !== "running") {
      audio.pause();
      audio.currentTime = 0;
    }
  } catch (error) {
    warn(error);
  } finally {
    audio.muted = false;
  }
}

/** Play the loaded track, reporting a browser autoplay refusal beside the live panel. */
function playMusic() {
  const audio = byId("audio");
  if (!(audio instanceof HTMLAudioElement)) return;
  try {
    audio.currentTime = 0;
  } catch (error) {
    warn(error);
  }
  try {
    const result = audio.play();
    if (result && typeof result.catch === "function") {
      result.catch((error) => {
        warn(error);
        setLiveMessage("could not play the track: press play on the audio player");
      });
    }
  } catch (error) {
    warn(error);
    setLiveMessage("could not play the track: press play on the audio player");
  }
}

/**
 * Schedule the local music to start at T0 on the server clock, using the ping/pong offset.
 *
 * @param {number} t0 the show start on the server clock, milliseconds since the epoch
 */
function scheduleMusic(t0) {
  if (!trackLoaded || byId("audio") === null) return;
  if (scheduledT0 === t0) return;
  clearStartTimer();
  scheduledT0 = t0;
  const audio = byId("audio");
  if (audio instanceof HTMLAudioElement) {
    try {
      audio.pause();
      audio.currentTime = 0;
    } catch (error) {
      warn(error);
    }
  }
  const delayMs = Math.max(0, t0 - (Date.now() + offsetMs));
  setLiveMessage(`music starts in ${(delayMs / 1000).toFixed(1)} s`);
  startTimer = setTimeout(() => {
    startTimer = null;
    setLiveMessage("");
    playMusic();
  }, delayMs);
}

/** Handle a change of the music file: swap the object URL and enable Start when a track is set. */
function handleTrackChange() {
  const input = byId("track");
  const file = input instanceof HTMLInputElement ? (input.files?.[0] ?? null) : null;
  const audio = byId("audio");
  stopMusic();
  scheduledT0 = null;
  if (trackUrl !== null) {
    URL.revokeObjectURL(trackUrl);
    trackUrl = null;
  }
  trackLoaded = false;
  if (file === null) {
    if (audio instanceof HTMLAudioElement) {
      audio.removeAttribute("src");
      audio.load();
    }
    renderLive();
    return;
  }
  trackUrl = URL.createObjectURL(file);
  if (audio instanceof HTMLAudioElement) {
    audio.src = trackUrl;
    audio.load();
  }
  trackLoaded = true;
  renderLive();
}

// --- Socket and clock sync ----------------------------------------------------------------------

/** Send the opening burst of pings, then one every `PING_INTERVAL_MS`. */
function startPings() {
  clearPingTimers();
  sendPing();
  for (let i = 1; i < PING_COUNT; i += 1) {
    pingTimers.add(setTimeout(sendPing, i * PING_SPACING_MS));
  }
  pingTimers.add(setInterval(sendPing, PING_INTERVAL_MS));
}

/** Cancel every pending ping timer. */
function clearPingTimers() {
  for (const handle of pingTimers) {
    clearTimeout(handle);
    clearInterval(handle);
  }
  pingTimers.clear();
}

/** Send one ping carrying the admin clock as `t0`; the server echoes it in the pong. */
function sendPing() {
  if (socket === null || socket.readyState !== WebSocket.OPEN) return;
  try {
    socket.send(JSON.stringify({ type: "ping", t0: Date.now() }));
  } catch (error) {
    warn(error);
  }
}

/**
 * Fold one pong into the clock estimate; unusable samples leave the previous offset in place.
 *
 * @param {{t0?: unknown, t1?: unknown, t2?: unknown}} message the pong frame
 */
function handlePong(message) {
  const { t0, t1, t2 } = message;
  if (![t0, t1, t2].every((value) => typeof value === "number" && Number.isFinite(value))) return;
  samples.push({ t0, t1, t2, t3: Date.now() });
  samples = samples.slice(-MAX_SAMPLES);
  const estimate = estimateOffset(samples);
  if (estimate === null) return;
  offsetMs = estimate.offsetMs;
  rttMs = estimate.rttMs;
  clockSynced = true;
  renderClock();
}

/**
 * Follow a live-state snapshot: show the armed show and state, and keep the music in step.
 *
 * @param {{state?: unknown, show_name?: unknown, t0?: unknown}} message the state frame
 */
function handleState(message) {
  liveState = typeof message.state === "string" ? message.state : "idle";
  armedName =
    typeof message.show_name === "string" && message.show_name !== "" ? message.show_name : null;
  const timeline = /** @type {{duration_ms?: unknown, cues?: unknown} | null} */ (message.timeline ?? null);
  showDurationMs =
    timeline !== null && typeof timeline.duration_ms === "number" ? timeline.duration_ms : null;
  liveCues = Array.isArray(timeline?.cues) ? timeline.cues : [];
  renderLive();
  const t0 = message.t0;
  const live = (liveState === "starting" || liveState === "running") && typeof t0 === "number";
  showT0 = live ? t0 : null;
  if (!live) setText("countdown", "");
  tick();
  drawLiveScore();
  if (!live) {
    scheduledT0 = null;
    stopMusic();
    return;
  }
  if (liveState === "starting") {
    scheduleMusic(t0);
    return;
  }
  // Already running: only catch up when the music is not playing (e.g. the page was reloaded).
  scheduledT0 = t0;
  const audio = byId("audio");
  if (trackLoaded && audio instanceof HTMLAudioElement && audio.paused) {
    const elapsedMs = Date.now() + offsetMs - t0;
    if (elapsedMs >= 0) {
      try {
        audio.currentTime = elapsedMs / 1000;
      } catch (error) {
        warn(error);
      }
      try {
        const result = audio.play();
        if (result && typeof result.catch === "function") {
          result.catch((error) => {
            warn(error);
            setLiveMessage("could not play the track: press play on the audio player");
          });
        }
      } catch (error) {
        warn(error);
      }
    }
  }
}

/** The admin pressed Stop: silence the music at once, without waiting for the snapshot. */
function handleStopFrame() {
  scheduledT0 = null;
  showT0 = null;
  setText("countdown", "");
  stopMusic();
  setLiveMessage("stopped");
}

/**
 * Handle one frame from the server.
 *
 * @param {string} text the raw JSON frame
 */
function handleMessage(text) {
  let message;
  try {
    message = JSON.parse(text);
  } catch (error) {
    warn(error);
    return;
  }
  if (message === null || typeof message !== "object") return;
  switch (message.type) {
    case "pong":
      handlePong(message);
      break;
    case "state":
      handleState(message);
      break;
    case "stop":
      handleStopFrame();
      break;
    case "error":
      warn(message.detail);
      break;
    default:
      break;
  }
}

/** Drop the socket, cancel the pings and schedule a reconnect after a few seconds. */
function handleDisconnect(connection) {
  if (socket === connection) socket = null;
  try {
    connection?.close();
  } catch (error) {
    warn(error);
  }
  clearPingTimers();
  if (reconnectTimer === null) {
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connectSocket();
    }, RECONNECT_MS);
  }
}

/** Open the public fan WebSocket and wire its events; a drop schedules a reconnect. */
function connectSocket() {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  let connection;
  try {
    connection = new WebSocket(`${scheme}//${location.host}/ws/fan`);
  } catch (error) {
    warn(error);
    handleDisconnect(null);
    return;
  }
  socket = connection;
  connection.addEventListener("open", () => {
    if (socket !== connection) return;
    startPings();
  });
  connection.addEventListener("message", (event) => {
    if (socket !== connection) return;
    handleMessage(event.data);
  });
  connection.addEventListener("error", () => {
    if (socket !== connection) return;
    warn("live socket error");
    handleDisconnect(connection);
  });
  connection.addEventListener("close", () => {
    if (socket !== connection) return;
    handleDisconnect(connection);
  });
}

/** Refresh the connected-fan count; only while logged in, so the login form is not spammed. */
async function refreshFans() {
  if (!loggedIn) return;
  const response = await adminFetch("/api/admin/live/fans");
  if (response === null || !response.ok) return;
  try {
    const body = await response.json();
    if (typeof body?.connected === "number") setText("fans", String(body.connected));
  } catch (error) {
    warn(error);
  }
}

// --- Live controls ------------------------------------------------------------------------------

/**
 * Arm a stored show for the next start; 409/422 messages show beside the live panel.
 *
 * @param {number} id the show id
 */
async function armShow(id) {
  const response = await adminFetch("/api/admin/live/arm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ show_id: id }),
  });
  if (response === null) return;
  if (!response.ok) {
    setLiveMessage(await errorDetail(response));
    return;
  }
  setLiveMessage("show armed");
  try {
    handleState(await response.json());
  } catch (error) {
    warn(error);
  }
}

/** Drop the armed show; 409/422 messages show beside the live panel. */
async function disarmShow() {
  const response = await adminFetch("/api/admin/live/disarm", { method: "POST" });
  if (response === null) return;
  if (!response.ok) {
    setLiveMessage(await errorDetail(response));
    return;
  }
  scheduledT0 = null;
  stopMusic();
  setLiveMessage("disarmed");
  try {
    handleState(await response.json());
  } catch (error) {
    warn(error);
  }
}

/** Start the armed show: the server picks T0 and the local music plays at T0 on its clock. */
async function startShow() {
  if (!(liveState === "armed" && trackLoaded)) return;
  unlockAudio().catch(warn);
  const response = await adminFetch("/api/admin/live/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (response === null) return;
  if (!response.ok) {
    setLiveMessage(await errorDetail(response));
    return;
  }
  let body;
  try {
    body = await response.json();
  } catch (error) {
    warn(error);
    return;
  }
  const t0 = body?.t0;
  if (typeof t0 !== "number" || !Number.isFinite(t0)) {
    setLiveMessage("start failed: no t0 in the response");
    return;
  }
  if (!clockSynced && typeof body?.server_now === "number") {
    // No pong yet: the response's own server time is still better than assuming no offset.
    offsetMs = body.server_now - Date.now();
  }
  scheduleMusic(t0);
}

/** Stop the show: the server broadcasts `stop` and the music pauses at once. */
async function stopShow() {
  scheduledT0 = null;
  stopMusic();
  const response = await adminFetch("/api/admin/live/stop", { method: "POST" });
  if (response === null) return;
  if (!response.ok) {
    setLiveMessage(await errorDetail(response));
    return;
  }
  setLiveMessage("stopped");
  try {
    handleState(await response.json());
  } catch (error) {
    warn(error);
  }
}

// --- Entry point --------------------------------------------------------------------------------

/** Wire the page up; the module's entry point once the document has been parsed. */
function init() {
  const loginForm = byId("login");
  if (loginForm instanceof HTMLFormElement) {
    loginForm.addEventListener("submit", (event) => {
      login(event).catch(warn);
    });
  }
  byId("logout")?.addEventListener("click", () => {
    logout().catch(warn);
  });
  byId("new-show")?.addEventListener("click", newShow);
  byId("save")?.addEventListener("click", () => {
    saveShow().catch(warn);
  });
  byId("preview")?.addEventListener("click", () => {
    previewShow().catch(warn);
  });
  byId("disarm")?.addEventListener("click", () => {
    disarmShow().catch(warn);
  });
  byId("start")?.addEventListener("click", () => {
    startShow().catch(warn);
  });
  byId("stop")?.addEventListener("click", () => {
    stopShow().catch(warn);
  });
  byId("track")?.addEventListener("change", () => {
    try {
      handleTrackChange();
    } catch (error) {
      warn(error);
    }
  });
  for (const id of ["show-blocks", "show-bpm", "show-beats-per-bar"]) {
    byId(id)?.addEventListener("input", drawEditorScore);
  }
  window.addEventListener("resize", drawScores);
  newShow();
  renderClock();
  renderLive();
  connectSocket();
  setInterval(() => {
    refreshFans().catch(warn);
  }, FANS_POLL_MS);
  setInterval(tick, TICK_MS);
  checkSession().catch(warn);
}

init();
