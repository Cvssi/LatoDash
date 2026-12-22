// "Show Lato": the streamer picks a window, and she gets to see a small picture of it now and then. Two ways, one page:
//   opened from LatoDash on the owner's own PC: the picture goes to LatoDash and stays on that PC, only a line of text goes to her;
//   opened from her button: the picture goes to her private Discord channel. The address comes in the part after # (never
//   sent to whoever hosts this page): #<webhook id>/<webhook token>
const EVERY = 10, AT_LEAST = 60;           // seconds: between two pictures; a sign of life when nothing changes
const QUALITY = 0.7, CHANGED = 6;          // CHANGED: average difference per pixel (0-255) that counts as new
const SHOT = 2.4, SHOTS = 4;                // the last four moments go in one picture, so she sees what happened
const BLACK = 15, FROZEN = 240;              // seconds of only black, or without a single changed dot, before she's told
const SHOW_EVERY = 8, SHOW_SHOT = 2;         // while a show is on: a look more often, and the subtitles apart from it:
const SUBS = 5, STRIPS = 8, STRIP = 0.26;   // one strip of the bottom of the picture a second, sent together every 5 seconds
const RIGHT = /^#(\d{15,21})\/([\w-]{50,100})$/;

const $ = (id) => document.getElementById(id);
const video = $("seen"), small = new OffscreenCanvas(32, 18), eye = small.getContext("2d", { willReadFrequently: true });
if (location.hash) sessionStorage.setItem("link", location.hash);      // this tab only: a reload still works
const link = RIGHT.exec(sessionStorage.getItem("link") ?? "");
const hook = link && `https://discord.com/api/v10/webhooks/${link[1]}/${link[2]}`;
const local = !hook && !sessionStorage.getItem("link") && ["127.0.0.1", "localhost"].includes(location.hostname);
const WIDTH = 1280;                       // of a single picture: small letters stay readable
history.replaceState(null, "", location.pathname);      // out of the address bar, so it isn't on stream or in history

let stream = null, beat = null, last = null, sent = 0, wait = 0, busy = false, shots = [], shot = 0;
let show = false, strips = [], letters = null, reading = false, read = 0;      // only on the owner's own PC
let before = null, lit = 0, moved = 0, told = "";       // when it last wasn't black, when anything last changed, what she was told about it
const TIPS = {
  black: "she only gets a black picture. fullscreen games do that: set the game to borderless window, or share your whole screen instead",
  frozen: "the picture hasn't changed for a few minutes. if you're playing: set the game to borderless window, or share your whole screen instead",
};
const say = (text) => { $("says").textContent = text; };

const differ = (a, b) => a.reduce((s, v, i) => s + Math.abs(v - b[i]), 0) / a.length;

function look() {                          // 32x18 grey picture of what's on now
  eye.drawImage(video, 0, 0, 32, 18);
  const p = eye.getImageData(0, 0, 32, 18).data, grey = [];
  for (let i = 0; i < p.length; i += 4) grey.push((p[i] + p[i + 1] + p[i + 2]) / 3);
  return grey;
}

const dark = (seen) => seen.filter((v) => v < 10).length >= 0.97 * seen.length;

function check(seen, now) {
  if (!dark(seen)) lit = now;
  if (!before || seen.some((v, i) => v !== before[i])) moved = now;
  before = seen;
}

const stuck = (now) => (now - lit > BLACK * 1000 ? "black" : now - moved > FROZEN * 1000 ? "frozen" : "");

function remember(now) {                   // the last four moments, half size each
  const width = Math.min(960, video.videoWidth), height = Math.round(video.videoHeight * width / video.videoWidth);
  const c = new OffscreenCanvas(width, height);
  c.getContext("2d").drawImage(video, 0, 0, width, height);
  const seen = look();
  check(seen, now);
  shots = [...shots, { c, seen }].slice(-SHOTS);
}

// the bottom of the picture, if its bright spots (white letters) changed since the last one
function strip() {
  const top = Math.round(video.videoHeight * (1 - STRIP)), high = video.videoHeight - top;
  const width = Math.min(960, video.videoWidth), height = Math.round(high * width / video.videoWidth);
  const c = new OffscreenCanvas(width, height), draw = c.getContext("2d", { willReadFrequently: true });
  draw.drawImage(video, 0, top, video.videoWidth, high, 0, 0, width, height);
  const p = draw.getImageData(0, 0, width, height).data, now = [];
  let bright = 0, other = 0;
  for (let i = 0; i < p.length; i += 8) {
    const on = Math.min(p[i], p[i + 1], p[i + 2]) > 190;
    now.push(on);
    bright += on;
    if (letters && letters[now.length - 1] !== on) other += 1;
  }
  const same = letters?.length === now.length && other < 0.1 * Math.max(bright, 100);
  letters = now;
  if (bright > 60 && !same) strips = [...strips, c].slice(-STRIPS);
}

async function subtitles(now) {
  if (reading || !strips.length || now - read < SUBS * 1000) return;
  reading = true;
  read = now;
  const [{ width, height }] = strips, all = strips.filter((c) => c.width === width && c.height === height);
  strips = [];
  const c = new OffscreenCanvas(width, height * all.length), draw = c.getContext("2d");
  all.forEach((x, i) => draw.drawImage(x, 0, i * height));
  try {
    const answer = await (await dash("subtitles", { body: await c.convertToBlob({ type: "image/jpeg", quality: 0.8 }) })).json();
    if (stream && answer.show === false) show = false;
  } catch { /* the next look says what's wrong */ } finally { reading = false; }
}

// four moments as a 2x2 picture, oldest top left; null when there's nothing to tell them apart (then one sharp one is better)
function moments() {
  const [first, ...more] = shots, { width, height } = first?.c ?? {};
  if (shots.length < SHOTS || shots.some((s) => s.c.width !== width || s.c.height !== height)) return null;
  if (more.every((s) => differ(s.seen, first.seen) < CHANGED)) return null;
  const c = new OffscreenCanvas(width * 2, height * 2), draw = c.getContext("2d");
  shots.forEach((s, i) => draw.drawImage(s.c, (i % 2) * width, i > 1 ? height : 0));
  return c.convertToBlob({ type: "image/jpeg", quality: QUALITY });
}

async function picture() {
  const scale = Math.min(1, WIDTH / video.videoWidth);
  const c = new OffscreenCanvas(Math.round(video.videoWidth * scale), Math.round(video.videoHeight * scale));
  c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
  return c.convertToBlob({ type: "image/jpeg", quality: QUALITY });
}

const later = (text) => { wait = Date.now() + 15000; say(text); return false; };

// both: true = she got it, false = not this time
async function toDiscord(why) {
  const four = why ? null : await moments(), form = new FormData();      // a plain form post: works from any page without asking Discord first
  if (why) form.append("files[0]", new Blob([why], { type: "text/plain" }), `${why}.txt`);
  else form.append("files[0]", four ?? await picture(), four ? "look4.jpg" : "look.jpg");
  const r = await fetch(hook, { method: "POST", body: form });
  if (r.status === 429) { wait = Date.now() + 1000 * (Number(r.headers.get("Retry-After")) || 5); return false; }
  if (r.status === 404 || r.status === 401) { stop("she's done watching. you can close this"); return false; }
  if (!r.ok) return later("discord didn't take that one, trying again");
  say("she's watching. keep this page open");
  return true;
}

const dash = (what, more, moments = 1) => fetch(`/api/eyes/${what}`, { method: "POST",
  headers: { "X-LatoDash": "1", "X-Keep": $("keep").checked ? "1" : "0", "X-Moments": String(moments),
             "X-Window": encodeURIComponent(stream?.getVideoTracks()[0]?.label ?? "").replaceAll("%3A", ":") }, ...more });

async function toLatoDash(why) {
  if (why) return (await dash(`stuck/${why}`)).ok || later("LatoDash didn't take that one, trying again");
  const four = await moments(), r = await dash("picture", { body: four ?? await picture() }, four ? SHOTS : 1), answer = await r.json();
  if (!r.ok) return later(answer.error);
  if (!stream) return false;               // stopped while the model was looking
  show = answer.show === true;
  if (answer.text) { $("saw").hidden = false; $("saw").textContent = answer.text; }
  if (answer.heard) { say("she's watching. keep this page open"); return true; }
  say(answer.heard === false ? "ready, but she isn't watching a stream of yours right now. this is what she'd see:"
    : "there's no connection to her right now. this is what she'd see:");
  last = null; wait = Date.now() + EVERY * 1000;      // as soon as she watches she gets a picture, also of a still screen
  return false;
}

async function tick() {
  const now = Date.now();
  if (stream && video.videoWidth && now - shot >= (show ? SHOW_SHOT : SHOT) * 1000 - 100) { shot = now; remember(now); }
  if (stream && video.videoWidth && show) { strip(); subtitles(now); }
  if (busy || !stream || now < wait || now - sent < (show ? SHOW_EVERY : EVERY) * 1000 || !video.videoWidth) return;
  busy = true;
  try {
    const why = stuck(now), seen = look();
    if (why) {
      if (why === told && now - sent < AT_LEAST * 1000) return;
      if (await (local ? toLatoDash(why) : toDiscord(why)) && stream) { told = why; sent = now; last = null; say(TIPS[why]); }
      return;
    }
    told = "";
    if (dark(seen)) return;                // a loading screen, or it's about to be "black"
    const same = last && [seen, ...shots.map((s) => s.seen)].every((s) => differ(s, last) < CHANGED);
    if (same && now - sent < AT_LEAST * 1000) return;
    if (await (local ? toLatoDash() : toDiscord())) { last = seen; sent = now; }
  } catch {
    later(local ? "LatoDash doesn't answer, trying again" : "no connection, trying again");
  } finally {
    busy = false;
  }
}

function stop(text) {
  if (!stream) return;
  beat.terminate();
  for (const t of stream.getTracks()) t.stop();
  stream = beat = last = before = null;
  sent = shot = 0;
  told = "";
  shots = strips = [];
  show = false;
  letters = null;
  video.srcObject = null;
  video.hidden = $("saw").hidden = true;
  $("go").textContent = "share";
  say(text);
}

function bye() {
  if (local) return void dash("stopped", { keepalive: true }).catch(() => {});
  // one string, no file object: Firefox can't read a file any more while the page closes
  const cut = "lato-bye", head = 'Content-Disposition: form-data; name="files[0]"; filename="bye.txt"\r\nContent-Type: text/plain';
  fetch(hook, { method: "POST", keepalive: true, headers: { "Content-Type": `multipart/form-data; boundary=${cut}` },
    body: `--${cut}\r\n${head}\r\n\r\nbye\r\n--${cut}--\r\n` }).catch(() => {});
}

$("go").onclick = async () => {
  if (stream) { bye(); return stop("stopped. she can't see anything now"); }
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 5, width: { max: 1920 } }, audio: false });
  } catch {
    return say("nothing picked, so she can't see anything. try again?");
  }
  stream.getVideoTracks()[0].onended = () => { bye(); stop("sharing ended. she can't see anything now"); };
  video.srcObject = stream;
  video.hidden = false;
  await video.play();
  $("go").textContent = "stop";
  say(local ? "waking up her eyes, the first picture takes about half a minute..." : "showing her...");
  lit = moved = Date.now();
  beat = new Worker("tick.js");
  beat.onmessage = tick;
};
addEventListener("pagehide", () => { if (stream) { bye(); stop(""); } });

$("keeping").hidden = !local;
if (!hook && !local) {
  $("go").hidden = true;
  say("this link doesn't work any more. ask lato for a new one");
} else if (!navigator.mediaDevices?.getDisplayMedia) {
  $("go").hidden = true;
  say("this browser can't share a screen. open the link on a computer");
}
