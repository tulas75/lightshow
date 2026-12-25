/**
 * The fan player: Join → torch (or a full-screen white/black fallback) → clock sync over
 * `/ws/fan` → play the compiled timeline on T0.
 *
 * Torch switches are slow, so they go through `createSerialSwitch`: one `applyConstraints` in
 * flight at a time, intermediate states dropped, and a permanent fallback to the screen when the
 * torch gives up.
 *
 * Plain ES module, no build step, no dependencies. The pure helpers at the top mirror the Python
 * maths in `lightshow.live.clock`, so the phone and the server agree on the clock offset.
 */

/** Pings sent in the opening burst right after the socket opens. */
export const PING_COUNT = 8;
/** Gap between the pings of the opening burst, in milliseconds. */
export const PING_SPACING_MS = 100;
/** Gap between the steady-state pings, in milliseconds. */
export const PING_INTERVAL_MS = 10_000;
/** How many clock samples the offset estimate is computed from. */
export const MAX_SAMPLES = 16;

/** Status shown whenever nothing is playing. */
const WAITING_STATUS = "Waiting for the show to start…";

/**
 * Round-trip time of one ping/pong sample.
 *
 * @param {{t0: number, t1: number, t2: number, t3: number}} sample phone send, server receive,
 *     server answer, phone receive, all in milliseconds
 * @returns {number} the round-trip time in milliseconds
 */
function sampleRtt(sample) {
  return sample.t3 - sample.t0 - (sample.t2 - sample.t1);
}

/**
 * JS twin of `lightshow.live.clock.estimate_offset`: drop samples with a negative round-trip
 * time, pick the lowest-RTT survivor and report its offset.
 *
 * `offsetMs` is positive when the server clock is ahead of the phone's; `samples` counts the
 * usable samples, not the input length. Returns `null` when no sample is usable — the JS
 * stand-in for the Python `ValueError` — so the caller keeps its previous offset, initially 0.
 *
 * @param {Array<{t0: number, t1: number, t2: number, t3: number}>} samples ping/pong samples, ms
 * @returns {{offsetMs: number, rttMs: number, samples: number} | null} the best estimate or null
 */
export function estimateOffset(samples) {
  const usable = samples.filter((sample) => sampleRtt(sample) >= 0);
  if (usable.length === 0) return null;
  let best = usable[0];
  for (const sample of usable) {
    if (sampleRtt(sample) < sampleRtt(best)) best = sample;
  }
  return {
    offsetMs: (best.t1 - best.t0 + (best.t2 - best.t3)) / 2,
    rttMs: sampleRtt(best),
    samples: usable.length,
  };
}

/**
 * The light state at `showMs`, by binary search over the sorted cue list.
 *
 * An empty list or a time before the first cue is off; otherwise the result is the `on` of the
 * last cue with `t_ms <= showMs`. Compiled timelines always end with an off cue at
 * `duration_ms`, so after the end this is off as well.
 *
 * @param {Array<{t_ms: number, on: boolean}>} cues cues relative to the show start, sorted
 * @param {number} showMs milliseconds since the show start
 * @returns {boolean} whether the light should be on
 */
export function lightAt(cues, showMs) {
  if (!cues || cues.length === 0) return false;
  let low = 0;
  let high = cues.length - 1;
  let found = -1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    if (cues[mid].t_ms <= showMs) {
      found = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  return found >= 0 && cues[found].on === true;
}

/**
 * Milliseconds since the show start for a reading of the phone clock.
 *
 * @param {number} nowMs phone clock now, milliseconds since the epoch
 * @param {number} offsetMs server clock minus phone clock, milliseconds
 * @param {number} t0Ms show start on the server clock, milliseconds since the epoch
 * @returns {number} negative before the start, past `duration_ms` after the end
 */
export function showMsAt(nowMs, offsetMs, t0Ms) {
  return nowMs + offsetMs - t0Ms;
}

/**
 * Reconnect delay after `attempt` failed connections: 1 s, 2 s, 4 s, 8 s, then 10 s forever.
 *
 * @param {number} attempt zero-based failed-connection counter
 * @returns {number} the delay in milliseconds
 */
export function backoffMs(attempt) {
  return Math.min(10_000, 1000 * 2 ** attempt);
}

/**
 * Serialise slow hardware switches: one `apply` in flight at a time, at most one pending state.
 *
 * `set(on)` records what the show wants and drops every intermediate state while a switch is
 * still running — the newest state wins, the skipped flashes are never replayed. A failed `apply`
 * leaves the confirmed state alone and is only retried when the show asks for something else, so
 * a permanently failing device cannot spin. Rejections are swallowed: playback must never stop.
 *
 * @param {(on: boolean) => Promise<void>} apply applies one state, may reject
 * @returns {{set: (on: boolean) => void, readonly pending: boolean}} the switch; `pending` is true
 *     while an `apply` is in flight
 */
export function createSerialSwitch(apply) {
  let inFlight = false;
  let wanted = null;
  let applied = null;

  async function flush() {
    inFlight = true;
    try {
      while (wanted !== applied) {
        const target = wanted;
        try {
          await apply(target);
        } catch {
          // The state could not be applied: keep `applied` as it is and only try again when the
          // show asks for something else, so a permanently failing track cannot spin.
          if (wanted === target) break;
          continue;
        }
        applied = target;
      }
    } finally {
      inFlight = false;
    }
  }

  return {
    set(on) {
      wanted = on;
      if (inFlight) return;
      flush().catch(warn);
    },
    get pending() {
      return inFlight;
    },
  };
}

/** Log a non-fatal problem without interrupting playback. */
function warn(error) {
  console.warn("lightshow:", error);
}

// --- Player state -------------------------------------------------------------------------------

/** The output chosen at Join: "torch", "screen" or null before joining. */
let mode = null;
/** The rear-camera track, kept for the whole session so we never re-prompt. */
let cameraTrack = null;
/** The live fan WebSocket, or null while disconnected. */
let socket = null;
/** Server clock minus phone clock, in milliseconds; kept when a new estimate is unusable. */
let offsetMs = 0;
/** The most recent ping/pong samples, at most `MAX_SAMPLES`. */
let samples = [];
/** The timeline of the show being played, or null while waiting. */
let timeline = null;
/** The show start on the server clock, or null while waiting. */
let t0Ms = null;
/** The pending animation frame, or null when the render loop is stopped. */
let frame = null;
/** Whether the show wants the light on, so we only ask the hardware when it changes. */
let lightOn = false;
/** The ping timers of the current socket. */
const pingTimers = new Set();
/** The pending reconnect timer, or null when none is scheduled. */
let reconnectTimer = null;
/** Failed connections since the last successful open. */
let attempt = 0;
/** The screen wake lock, where the browser grants one. */
let wakeLock = null;

// --- DOM helpers --------------------------------------------------------------------------------

/**
 * Set the status line.
 *
 * @param {string} text the text to show
 */
function setStatus(text) {
  const node = document.getElementById("status");
  if (node && node.textContent !== text) node.textContent = text;
}

/**
 * Set the mode label.
 *
 * @param {string} text the text to show
 */
function setModeLabel(text) {
  const node = document.getElementById("mode");
  if (node) node.textContent = text;
}

/**
 * Tell the stylesheet where the fan is: the page restyles itself from these two attributes.
 *
 * @param {"join" | "waiting" | "starting" | "running"} phase the current phase
 */
function setPhase(phase) {
  const { dataset } = document.body;
  if (dataset.phase !== phase) dataset.phase = phase;
  if (mode !== null && dataset.mode !== mode) dataset.mode = mode;
}

/**
 * The status shown while nothing is playing, naming the active output once the fan has joined.
 *
 * @returns {string} the waiting status text
 */
function waitingStatus() {
  return mode === null ? WAITING_STATUS : `${WAITING_STATUS} (${mode})`;
}

// --- Light output -------------------------------------------------------------------------------

/** Torch `applyConstraints` failures in a row before the player gives up on the torch. */
const TORCH_FAILURE_LIMIT = 3;
/** Consecutive torch failures since the last successful switch. */
let torchFailures = 0;
/** The torch switch: one `applyConstraints` at a time, intermediate states dropped. */
const torchSwitch = createSerialSwitch(applyTorch);

/**
 * Switch the light. Call this only when the boolean changes: a torch `applyConstraints` costs
 * 50–150 ms, so the render loop must never do it per frame.
 *
 * @param {boolean} on whether the light should be on
 */
function applyLight(on) {
  // The state the *show* wants, not what the hardware has confirmed: in torch mode the serial
  // switch applies it when the previous call settles, in screen mode it is painted at once.
  lightOn = on;
  if (mode === "torch") {
    torchSwitch.set(on);
    return;
  }
  if (mode === "screen") {
    const light = document.getElementById("light");
    if (light) light.style.background = on ? "#ffffff" : "#000000";
  }
}

/**
 * Apply one torch state — the only place the torch is touched. The serial switch calls this one
 * at a time; a rejection is rethrown so the switch does not record the state as applied.
 *
 * @param {boolean} on whether the torch should be on
 * @returns {Promise<void>} resolves once the hardware confirmed the state
 */
async function applyTorch(on) {
  if (mode !== "torch" || !cameraTrack) return;
  if (cameraTrack.readyState === "ended") {
    fallbackToScreen("camera track ended");
    return;
  }
  try {
    await cameraTrack.applyConstraints({ advanced: [{ torch: on }] });
  } catch (error) {
    torchFailures += 1;
    warn(error);
    if (torchFailures >= TORCH_FAILURE_LIMIT) {
      fallbackToScreen(`torch applyConstraints failed ${TORCH_FAILURE_LIMIT} times in a row`);
    }
    throw error;
  }
  torchFailures = 0;
}

/**
 * Give up on the torch for the rest of the session: switch to the screen, which takes over the
 * current light state at once. The camera track and the session are kept — the torch is simply
 * never called again, because `applyLight` no longer routes there.
 *
 * @param {string} reason why the torch was abandoned, for the console
 */
function fallbackToScreen(reason) {
  if (mode !== "torch") return;
  warn(reason);
  mode = "screen";
  setModeLabel("Mode: screen (torch failed)");
  document.body.dataset.mode = mode;
  requestFullscreen();
  // The mode is already "screen", so this paints #light with the state the show wants right now.
  applyLight(lightOn);
}

/**
 * Open the rear camera; resolves to null when there is no camera or permission was refused.
 *
 * @returns {Promise<MediaStreamTrack | null>} the video track, if any
 */
async function openCamera() {
  if (!navigator.mediaDevices?.getUserMedia) return null;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "environment" },
    });
    return stream.getVideoTracks()[0] ?? null;
  } catch (error) {
    warn(error);
    return null;
  }
}

/**
 * Whether the camera track can switch its torch; only some Android browsers say so.
 *
 * @param {MediaStreamTrack | null} track the video track, if any
 * @returns {boolean} true when the torch capability is advertised
 */
function hasTorch(track) {
  return track?.getCapabilities?.().torch === true;
}

/**
 * Best-effort full screen for screen mode; a refusal (iPhone, no gesture left) is ignored.
 */
function requestFullscreen() {
  try {
    const result = document.documentElement.requestFullscreen?.();
    if (result && typeof result.catch === "function") result.catch(() => {});
  } catch (error) {
    warn(error);
  }
}

/** Keep the screen awake where the browser allows it; failures are ignored. */
async function requestWakeLock() {
  try {
    wakeLock = (await navigator.wakeLock?.request("screen")) ?? null;
  } catch (error) {
    warn(error);
  }
}

// --- Clock sync ---------------------------------------------------------------------------------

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

/** Send one ping carrying the phone time as `t0`; the server echoes it in the pong. */
function sendPing() {
  if (socket === null || socket.readyState !== WebSocket.OPEN) return;
  socket.send(JSON.stringify({ type: "ping", t0: Date.now() }));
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
  if (estimate !== null) offsetMs = estimate.offsetMs;
}

// --- Show playback ------------------------------------------------------------------------------

/**
 * Follow a live-state snapshot: play the timeline when the show is starting or running, and
 * wait with the light off when it is armed or idle.
 *
 * @param {{state?: unknown, timeline?: unknown, t0?: unknown}} message the state frame
 */
function handleState(message) {
  const { state, timeline: nextTimeline, t0 } = message;
  const playable =
    (state === "starting" || state === "running") &&
    nextTimeline !== null &&
    typeof nextTimeline === "object" &&
    Array.isArray(nextTimeline.cues) &&
    typeof nextTimeline.duration_ms === "number" &&
    typeof t0 === "number" &&
    Number.isFinite(t0);
  if (playable) {
    timeline = nextTimeline;
    t0Ms = t0;
    setStatus(state === "starting" ? "Show starting…" : "Show running");
    setPhase(state);
    startLoop();
    return;
  }
  stopPlaying();
  setStatus(waitingStatus());
}

/** The admin pressed Stop: light off at once, without waiting for the snapshot that follows. */
function handleStop() {
  stopPlaying();
  setStatus(waitingStatus());
}

/** Turn the light off, end the render loop and forget the show. */
function stopPlaying() {
  stopLoop();
  if (lightOn) applyLight(false);
  timeline = null;
  t0Ms = null;
  setPhase("waiting");
}

/** Start the render loop unless it is already running. */
function startLoop() {
  if (frame !== null) return;
  frame = requestAnimationFrame(render);
}

/** Cancel the render loop. */
function stopLoop() {
  if (frame !== null) {
    cancelAnimationFrame(frame);
    frame = null;
  }
}

/**
 * One animation frame: work out the cue for the current time and switch the light only when the
 * boolean changed. Past the end of the timeline the light goes off and the loop stops.
 */
function render() {
  frame = null;
  if (timeline === null || t0Ms === null) return;
  const showMs = showMsAt(Date.now(), offsetMs, t0Ms);
  const on = lightAt(timeline.cues, showMs);
  if (on !== lightOn) applyLight(on);
  // The server sends no message at T0, so the page relabels itself when the show begins.
  if (showMs >= 0) {
    setStatus("Show running");
    setPhase("running");
  }
  if (showMs > timeline.duration_ms) {
    if (lightOn) applyLight(false);
    stopPlaying();
    setStatus(waitingStatus());
    return;
  }
  frame = requestAnimationFrame(render);
}

// --- Socket -------------------------------------------------------------------------------------

/** Open the fan WebSocket and wire its events; a drop schedules a reconnect. */
function connect() {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  const connection = new WebSocket(`${scheme}//${location.host}/ws/fan`);
  socket = connection;
  connection.addEventListener("open", () => {
    if (socket !== connection) return;
    attempt = 0;
    startPings();
  });
  connection.addEventListener("message", (event) => {
    if (socket !== connection) return;
    handleMessage(event.data);
  });
  connection.addEventListener("error", () => {
    if (socket !== connection) return;
    console.warn("lightshow: fan socket error");
    handleDisconnect();
  });
  connection.addEventListener("close", () => {
    if (socket !== connection) return;
    handleDisconnect();
  });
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
      handleStop();
      break;
    case "error":
      console.warn("lightshow: server error", message.detail);
      break;
    default:
      break;
  }
}

/** Drop the socket: light off, timers cancelled, reconnect scheduled with backoff. */
function handleDisconnect() {
  const connection = socket;
  socket = null;
  try {
    connection?.close();
  } catch (error) {
    warn(error);
  }
  clearPingTimers();
  stopPlaying();
  scheduleReconnect();
}

/** Reconnect after the backoff for the current attempt; mode and camera track are kept. */
function scheduleReconnect() {
  if (reconnectTimer !== null) return;
  const delay = backoffMs(attempt);
  attempt += 1;
  setStatus(`Reconnecting in ${Math.round(delay / 1000)} s…`);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connect();
  }, delay);
}

// --- Join ---------------------------------------------------------------------------------------

/**
 * Join the show: ask for the camera, pick torch or screen mode and connect the socket. Runs from
 * the Join click, the user gesture the browser needs for camera and full screen.
 *
 * @returns {Promise<void>} resolves once the socket has been opened
 */
async function join() {
  const button = document.getElementById("join");
  if (button) button.disabled = true;
  setStatus("Joining…");
  cameraTrack = await openCamera();
  if (hasTorch(cameraTrack)) {
    mode = "torch";
    setModeLabel("Mode: torch");
  } else {
    mode = "screen";
    setModeLabel("Mode: screen");
    requestFullscreen();
  }
  // A camera that disappears mid-show (revoked permission, another app taking it) ends the
  // torch too: fall back to the screen once instead of switching a dead track forever.
  cameraTrack?.addEventListener?.("ended", () => {
    if (mode === "torch") fallbackToScreen("camera track ended");
  });
  await requestWakeLock();
  offsetMs = 0;
  samples = [];
  attempt = 0;
  setStatus(waitingStatus());
  setPhase("waiting");
  connect();
}

/** Wire the Join button; the module's entry point once the page has loaded. */
function start() {
  const button = document.getElementById("join");
  if (!button) return;
  button.addEventListener("click", () => {
    if (mode !== null) return;
    join().catch(warn);
  });
}

start();
