// Connects scrolling and the "Release the thief" button to the 3D scene in scene.js.
// Uses the helpers api(), el() and $() from app.js, which loads first.
const page = document.documentElement, journey = document.querySelector(".journey");
const checks = [...document.querySelectorAll(".check")], labels = [...document.querySelectorAll("#labels li")];
const calm = page.classList.contains("calm"); // set in index.html when the computer asks for less motion
let scene = null, position = 0, raiding = false, stopped = [0, 0, 0, 0];

const target = () => Math.min(1, Math.max(0, scrollY / (journey.offsetHeight - innerHeight)));
const fade = (x) => Math.max(0, Math.min(1, x));

function words(p) {
  $("hero").style.opacity = raiding ? 0 : fade(1 - p / 0.06);
  $("hero").inert = raiding || p > 0.04;
  checks.forEach((check, i) => {
    const away = (p - (0.225 + i * 0.165)) / 0.0825; // 0 when this check is in the middle of its turn
    check.style.opacity = raiding ? 0 : fade(2.4 - Math.abs(away) * 2.6);
    check.style.transform = `translateY(${-away * 30}px)`;
  });
  if (innerWidth > 760) labels.forEach((label, i) => { // on a phone the labels are a plain row, set in style.css
    const { x, y } = scene.place(i);
    const half = label.offsetWidth / 2, left = Math.min(x - half, innerWidth - half * 2 - 24); // keep it on the screen
    label.style.transform = `translate(${left}px, ${y}px)`;
  });
  $("labels").style.opacity = raiding ? 1 : fade(1 - p / 0.06);
  $("paperfade").style.opacity = fade((p - 0.95) / 0.04);
}

function frame() {
  requestAnimationFrame(frame);
  if (document.hidden || scrollY > journey.offsetHeight) return; // nothing to draw while the scene is out of view
  position += (target() - position) * 0.1; // ease toward the scroll position
  scene.draw(position);
  words(position);
}

const pause = (ms) => new Promise((done) => setTimeout(done, ms));

function tally() {
  labels.forEach((label, i) => { label.lastElementChild.textContent = raiding ? `stopped ${stopped[i]}` : ""; });
}

async function raid() {
  raiding = true;
  stopped = [0, 0, 0, 0];
  tally();
  scrollTo({ top: 0, behavior: "instant" });
  $("raid").hidden = false;
  $("raidEnd").hidden = true;
  $("raidCount").textContent = "0";
  $("raidLabel").textContent = "attacks";
  $("raidLine").textContent = "The thief is attacking a copy of the store right now…";
  try {
    const r = await api("/api/proofs/thief", {});
    let shown = 0, count = 0;
    const land = (move) => {
      $("raidCount").textContent = ++count;
      if (move.check) stopped[move.check - 1]++;
      tally();
      if (performance.now() - shown < 700) return; // slow enough to read
      shown = performance.now();
      $("raidLine").replaceChildren(el("b", {}, move.tried), el("span", { class: move.check ? "stopped" : "paid" }, move.result));
    };
    if (scene && !calm) {
      scene.attack(r.log, 11, land);
      await pause(13600);
    } else r.log.forEach(land);
    if (!raiding) return; // the visitor went back while it was running
    $("raidLabel").textContent = r.ok ? "attacks. Nothing stolen." : "attacks. Something got through.";
    $("raidLine").replaceChildren();
    $("raidText").textContent = r.ok
      ? `${count - stopped.reduce((a, b) => a + b)} orders really did qualify and were refunded the amount the rules set. The person check stopped nobody, because this attack comes with a reviewer who approves everything unread. The other three still held.`
      : r.broken.join(" ");
    $("raidLog").replaceChildren(...r.log.map((m) => el("li", {}, el("b", {}, m.tried), el("span", { class: m.check ? "stopped" : "paid" }, m.result))));
    $("raidEnd").hidden = false;
  } catch (err) {
    $("raidLine").textContent = err.message;
    await pause(3000);
    leave();
  }
}

function leave() {
  $("raid").hidden = true;
  raiding = false;
  tally();
  scene?.stop();
}

$("release").onclick = raid;
$("again").onclick = raid;
$("leave").onclick = leave;
addEventListener("scroll", () => { if (raiding && scrollY > 120) leave(); }, { passive: true });
const topBar = () => $("nav").classList.toggle("away", $("desk").getBoundingClientRect().top < 60);
addEventListener("scroll", topBar, { passive: true });
topBar();
$("motion").hidden = !calm;
$("motion").onclick = () => { localStorage.motion = "on"; location.reload(); };

// Without WebGL, or when the visitor prefers less motion, the same words appear as an ordinary page.
try {
  await document.fonts.load("700 78px Archivo");
  const { createScene } = await import("./scene.js");
  scene = createScene($("scene"));
} catch (err) {
  console.warn("The 3D scene is off:", err);
  $("scene").hidden = true;
}
if (scene && !calm) {
  position = target();
  frame();
} else {
  page.classList.add("still");
  scene?.draw(0);
}
page.classList.add("ready");
