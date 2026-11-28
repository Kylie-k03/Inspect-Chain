// Verifier page: file loading and rendering. Owner: P2. P2 Task 9.
// All checks run in verify.js, in this browser. Nothing is uploaded anywhere.

import { verifyBundle, groupFingerprint } from "./verify.js";

const ICON = { pass: "✓", fail: "✗", skip: "–" };
const WORD = { pass: "Pass", fail: "Fail", skip: "Not checked" };

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}

function readHashParams() {
  const params = new URLSearchParams(location.hash.replace(/^#/, ""));
  const root = params.get("root");
  const fp = params.get("fp");
  if (root) document.getElementById("buyer-root").value = root;
  if (fp) document.getElementById("buyer-fp").value = groupFingerprint(fp.toUpperCase());
}

let loaded = null; // { name, bundle }

async function run() {
  const out = document.getElementById("result");
  out.replaceChildren();
  if (!loaded) return;
  const progress = el("p", { class: "progress", role: "status" }, "Checking…");
  out.append(progress);
  let res;
  try {
    res = await verifyBundle(loaded.bundle, {
      buyerRoot: document.getElementById("buyer-root").value,
      expectedFingerprint: document.getElementById("buyer-fp").value,
      onProgress: (i, n) => { progress.textContent = `Hashing records… ${i} of ${n}`; },
    });
  } catch (e) {
    out.replaceChildren(el("p", { class: "error", role: "alert" }, `The bundle could not be checked: ${e.message}`));
    return;
  }
  render(res, out);
}

function render(res, out) {
  const b = loaded.bundle;
  const m = b.manifest || {};
  const banner = el("section", { class: `banner ${res.ok ? "ok" : "bad"}`, role: "status", "aria-live": "polite" },
    el("span", { class: "big-icon", "aria-hidden": "true" }, res.ok ? "✓" : "✗"),
    el("div", {},
      el("h2", {}, res.label),
      el("p", {}, res.ok
        ? `Audit: ${res.flags.length} flag${res.flags.length === 1 ? "" : "s"}${res.flags.length ? " (listed below)" : ""}`
        : res.failedIndex !== null
          ? `First problem at record ${res.failedIndex}${res.failedSerial ? ` (${res.failedSerial})` : ""}.`
          : "See the failed check below.")));

  const list = el("ol", { class: "checks" });
  for (const c of res.checks) {
    list.append(el("li", { class: c.status },
      el("span", { class: "icon", "aria-hidden": "true" }, ICON[c.status]),
      el("div", {}, el("strong", {}, `${c.title}: ${WORD[c.status]}`), el("p", {}, c.detail))));
  }

  const facts = el("dl", { class: "facts" });
  const fact = (k, v) => facts.append(el("dt", {}, k), el("dd", {}, v ?? "–"));
  fact("File", loaded.name);
  fact("Batch", m.batch_id);
  fact("Lot", b.signature?.covers?.lot);
  fact("Records", String(b.records?.length ?? 0));
  fact("Signed at (UTC)", b.signature?.signed_at);
  fact("Key fingerprint", groupFingerprint(b.signature?.fingerprint));
  fact("Root hash (recomputed)", res.tip);

  out.replaceChildren(banner, list, facts);
  if (res.flags.length) {
    out.append(el("h3", {}, "Audit flags"), el("ul", { class: "flags" }, ...res.flags.map((f) => el("li", {}, f))));
  }
  if (b.report_manifest?.seeded) out.append(el("p", { class: "seeded" }, "This bundle contains SEEDED demo data, not real inspections."));
  if (res.notes.length) out.append(el("ul", { class: "notes" }, ...res.notes.map((n) => el("li", {}, n))));
}

async function loadFile(file) {
  const out = document.getElementById("result");
  try {
    if (file.size > 200 * 1024 * 1024) throw new Error("file larger than 200 MB");
    const text = await file.text();
    loaded = { name: file.name, bundle: JSON.parse(text) };
  } catch (e) {
    loaded = null;
    out.replaceChildren(el("p", { class: "error", role: "alert" },
      `Could not read ${file.name}: ${e.message}. Choose the bundle.json file (unzip bundle.zip first).`));
    return;
  }
  await run();
}

export function init() {
  readHashParams();
  const input = document.getElementById("file");
  const drop = document.getElementById("drop");
  input.addEventListener("change", () => input.files[0] && loadFile(input.files[0]));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    if (e.dataTransfer.files[0]) loadFile(e.dataTransfer.files[0]);
  });
  document.getElementById("recheck").addEventListener("click", run);
  if (!globalThis.crypto?.subtle) {
    document.getElementById("result").replaceChildren(el("p", { class: "error", role: "alert" },
      "This browser does not offer Web Crypto here. Open the page directly from disk or over HTTPS."));
  }
}
