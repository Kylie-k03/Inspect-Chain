// End-to-end in a real browser (Microsoft Edge via playwright-core): the owner runs setup,
// rules, a batch dashboard and sign-off, then the downloaded bundle is checked with the real
// verifier code. Owner: P2.
//
//   npm run e2e            (from frontend/; needs Edge or Chrome installed and the Python .venv)
//
// Starts tests/e2e/serve_backend.py (real app + fakes for P1/P3 functions) and a production
// build of the console, so nothing on your normal ports or data folder is touched.

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { verifyBundle } from "../../verifier/src/verify.js";

const FRONTEND = resolve(fileURLToPath(new URL("..", import.meta.url)));
const ROOT = resolve(FRONTEND, "..");
const OUT = join(FRONTEND, "e2e", "output");
const API_PORT = 8790;
const WEB = "http://localhost:4173";
const API = `http://127.0.0.1:${API_PORT}`;
const PY = process.platform === "win32" ? join(ROOT, ".venv", "Scripts", "python.exe") : join(ROOT, ".venv", "bin", "python");
const VITE = join(FRONTEND, "node_modules", "vite", "bin", "vite.js");
const procs = [];

function start(cmd, args, opts = {}) {
  const p = spawn(cmd, args, { stdio: ["ignore", "pipe", "pipe"], ...opts });
  p.stderr.on("data", (d) => process.env.E2E_VERBOSE && process.stderr.write(d));
  procs.push(p);
  return p;
}

async function waitFor(url, ms = 30000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try { if ((await fetch(url)).ok) return; } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`timed out waiting for ${url}`);
}

const step = (msg) => console.log(`  ✓ ${msg}`);

/** Pick an option by visible text once the list has loaded (it arrives from the API). */
async function choose(page, label, text) {
  const select = page.getByLabel(label, { exact: true });
  await select.locator("option", { hasText: text }).waitFor({ state: "attached" });
  const value = await select.locator("option", { hasText: text }).first().getAttribute("value");
  await select.selectOption(value);
}

async function run() {
  const data = mkdtempSync(join(tmpdir(), "inspect-chain-e2e-"));
  // 1. backend + production build of the console pointed at it
  start(PY, [join(ROOT, "tests", "e2e", "serve_backend.py"), "--port", String(API_PORT), "--data-dir", data, "--origin", WEB], { cwd: ROOT });
  const build = spawnSync(process.execPath, [VITE, "build", "--outDir", join(OUT, "dist"), "--emptyOutDir"],
    { cwd: FRONTEND, env: { ...process.env, VITE_API_BASE: API }, encoding: "utf8" });
  if (build.status !== 0) throw new Error(`build failed:\n${build.stderr}`);
  start(process.execPath, [VITE, "preview", "--outDir", join(OUT, "dist"), "--port", "4173", "--strictPort"], { cwd: FRONTEND });
  await waitFor(`${API}/health`);
  await waitFor(`${WEB}/login`);

  let browser;
  try {
    browser = await chromium.launch({ channel: "msedge", headless: true });
  } catch {
    browser = await chromium.launch({ channel: "chrome", headless: true });
  }
  const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  try {
    // 2. login
    await page.goto(`${WEB}/login`);
    await page.getByRole("tab", { name: "Operator login" }).click(); // unit-code form (seeded unit, no account)
    await page.getByLabel("Unit code").fill("U-E2E");
    await page.getByLabel("Name").fill("owner");
    await page.getByLabel("Password or PIN").fill("owner-pass-e2e");
    await page.getByRole("button", { name: "Log in" }).click();
    await page.waitForURL("**/owner/batches");
    await page.getByText("DEMO MODE").waitFor();
    step("owner logs in; DEMO MODE banner shown");

    // 3. setup: product, region drawn on a reference photo, signing key
    await page.getByRole("link", { name: "Setup" }).click();
    await page.getByLabel("New product name").fill("E2E carton");
    await page.getByRole("button", { name: "Create product" }).click();
    await page.getByRole("heading", { name: "3. Inspection region" }).waitFor();
    await page.getByLabel("Reference photo").setInputFiles(join(data, "reference.png"));
    const img = page.getByAltText("Reference photo of the product");
    await img.waitFor();
    const box = await img.boundingBox();
    await page.mouse.move(box.x + box.width * 0.25, box.y + box.height * 0.25);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.75, box.y + box.height * 0.75, { steps: 8 });
    await page.mouse.up();
    const roiText = await page.getByTestId("roi-values").textContent();
    if (!roiText.includes("of a 800 × 600 photo")) throw new Error(`ROI not drawn: ${roiText}`);
    await page.getByRole("button", { name: "Save region" }).click();
    await page.getByLabel("I understand a locked region cannot be changed").check();
    await page.getByRole("button", { name: "Lock region" }).click();
    await page.getByText("The region is locked").waitFor();
    await page.getByPlaceholder("Your password").fill("owner-pass-e2e");
    await page.getByRole("button", { name: "Create signing key" }).click();
    await page.getByText("Signing key ready").waitFor();
    step(`setup: product, region (${roiText.trim()}), locked, signing key`);

    // 4. rules: new version, confirm, activate
    await page.getByRole("link", { name: "Rules" }).click();
    await choose(page, "Product", "E2E carton");
    await page.getByLabel("Defect type 1").fill("stain");
    await page.getByLabel("Max area 1").fill("2");
    await page.getByLabel("Buyer specification text (its hash is recorded)").fill("ACME carton spec rev 3: stains over 2% rejected");
    await page.getByRole("button", { name: "Save as new version" }).click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await page.getByText("✓ confirmed").waitFor();
    await page.getByRole("button", { name: /^Activate/ }).click();
    await page.getByRole("heading", { name: /Version v1\s*active/i }).waitFor();
    step("rules: v1 drafted, confirmed, activated");

    // 5. open a batch, scans arrive, dashboard shows the decision
    await page.getByRole("link", { name: "Batches" }).click();
    await choose(page, "Product", "E2E carton");
    await page.getByLabel("Lot / consignment code").fill("LOT-E2E-1");
    await page.getByLabel("Items in the batch").fill("4");
    await page.getByRole("button", { name: "Open batch" }).click();
    await page.waitForURL("**/owner/batches/B-*");
    const batchId = page.url().split("/").pop();
    const r = await fetch(`${API}/__e2e__/scans`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ batch_id: batchId, finals: ["pass", "pass", "pass", "fail"] }) });
    if (!r.ok) throw new Error(`scans not added: ${await r.text()}`);
    await page.getByText("4 / 4 (100.0%)").waitFor({ timeout: 15000 }); // dashboard polls
    await page.getByText("Dispatch: HOLD").waitFor();
    await page.getByText("defect rate 25.0% (1 of 4) above limit 5.0%").waitFor();
    step(`batch ${batchId}: dashboard shows 4 scans and HOLD with its reason`);

    // 6. complete and sign
    await page.getByRole("button", { name: "Mark complete" }).click();
    await page.getByRole("link", { name: "Review and sign" }).click();
    await page.getByText("The dispatch decision is not READY").waitFor();
    const signBtn = page.getByRole("button", { name: "Sign and lock batch" });
    if (!(await signBtn.isDisabled())) throw new Error("sign button enabled without password and acknowledgement");
    await page.getByLabel("Re-enter your password").fill("owner-pass-e2e");
    await page.getByLabel(/Buyer email/).fill("buyer@example.com");
    await page.getByRole("checkbox").check();
    await signBtn.click();
    await page.getByText(/is signed and read-only/).waitFor();
    const root = (await page.getByTestId("root").textContent()).trim();
    const buyerLink = (await page.locator("span.mono.wrap-all", { hasText: "/buyer#token=" }).textContent()).trim();
    step(`signed; root ${root.slice(0, 16)}…; buyer link issued`);

    // 7. back on the dashboard: nothing can change the batch; download and check the bundle
    await page.getByRole("link", { name: "Back to the batch" }).click();
    await page.getByRole("heading", { name: "Signature" }).waitFor();
    if (await page.getByRole("button", { name: "Mark complete" }).count()) throw new Error("signed batch still offers Mark complete");
    const [download] = await Promise.all([page.waitForEvent("download"),
      page.getByRole("button", { name: "Download bundle.json" }).click()]);
    const file = join(OUT, `${batchId}-bundle.json`);
    await download.saveAs(file);
    const result = await verifyBundle(JSON.parse(readFileSync(file, "utf8")), { buyerRoot: root });
    if (!result.ok) throw new Error(`downloaded bundle does not verify: ${JSON.stringify(result.checks)}`);
    step(`downloaded bundle: ${result.label}, all checks ${result.checks.map((c) => c.status).join("/")}`);

    // 8. the owner opens the report from the dashboard
    await page.getByRole("link", { name: "View report" }).click();
    await page.waitForURL(`**/owner/batches/${batchId}/report`);
    const ownerReport = page.frameLocator(`iframe[title="Inspection report for batch ${batchId}"]`);
    await ownerReport.getByRole("heading", { name: "Inspection report" }).waitFor();
    await ownerReport.getByText("4 of 4 items inspected").first().waitFor();
    step("owner: View report shows the signed report on the page");

    // 9. the buyer opens the link in their own browser: portal, report, decision
    const buyerContext = await browser.newContext({ viewport: { width: 1100, height: 900 } });
    const buyer = await buyerContext.newPage();
    await buyer.goto(buyerLink);
    await buyer.getByRole("heading", { name: new RegExp(`Batch ${batchId}`) }).waitFor();
    if (buyer.url().includes("token=")) throw new Error(`the token stayed in the address bar: ${buyer.url()}`);
    await buyer.getByRole("heading", { name: "Supplier's decision: HOLD" }).waitFor();
    await buyer.getByRole("link", { name: "View report" }).click();
    await buyer.frameLocator(`iframe[title="Inspection report for batch ${batchId}"]`)
      .getByRole("heading", { name: "Inspection report" }).waitFor();
    await buyer.getByRole("link", { name: "Back to the batch" }).click();
    await buyer.getByLabel("Notes (optional)").fill("received in good order");
    await buyer.getByRole("button", { name: "Accept batch" }).click();
    await buyer.getByText(/You accepted this batch/).waitFor();
    await buyer.reload(); // same tab: the stored token still works without the link
    await buyer.getByText(/You accepted this batch/).waitFor();
    await buyer.screenshot({ path: join(OUT, "buyer-portal.png"), fullPage: true });
    await buyerContext.close();
    step("buyer: link opens the portal (token removed from the address), report shown, batch accepted");

    // 10. a new factory signs up (email + SMS codes), then signs in with password + code
    const newContext = await browser.newContext({ viewport: { width: 1100, height: 1000 } });
    const reg = await newContext.newPage();
    const lastCode = async (channel, purpose) => {
      const list = await (await fetch(`${API}/__e2e__/codes`)).json();
      const hit = list.filter((m) => m.channel === channel && m.purpose === purpose).pop();
      if (!hit) throw new Error(`no ${purpose} code sent by ${channel}`);
      return hit.code;
    };
    const typeCode = async (page, code) => {
      await page.getByLabel("Digit 1 of 6").click();
      await page.keyboard.type(code);
    };
    await reg.goto(`${WEB}/login`);
    await reg.getByRole("link", { name: "Create a factory account" }).click();
    await reg.getByLabel("Factory / company name").fill("Second Test Factory");
    await reg.getByLabel("Manufacturing category").selectOption({ index: 1 });
    await reg.getByLabel("Factory address").fill("Plot 7, Industrial Area, Pune");
    await reg.getByLabel("Your full name").fill("Asha Rao");
    await reg.getByLabel("Username").fill("asharao");
    await reg.getByLabel("Email address").fill("asha@factory2.example");
    await reg.getByLabel("Mobile number with country code").fill("+91 98765 43210");
    await reg.getByLabel("Password", { exact: true }).fill("Ridge-Paper-42");
    await reg.getByLabel("Confirm password").fill("Ridge-Paper-42");
    await reg.getByRole("button", { name: "Create account and send codes" }).click();
    await reg.waitForURL("**/register/verify-email");
    await typeCode(reg, await lastCode("email", "register_email"));
    await reg.waitForURL("**/register/verify-mobile");
    await typeCode(reg, await lastCode("sms", "register_mobile"));
    await reg.waitForURL("**/register/success");
    const factoryId = (await reg.locator("dd.mono").first().textContent()).trim();
    if (!/^UNIT-\d{3}$/.test(factoryId)) throw new Error(`unexpected factory id ${factoryId}`);
    await reg.getByRole("link", { name: "Sign in" }).click();
    await reg.getByLabel("Username or email").fill("asha@factory2.example");
    await reg.getByLabel("Password", { exact: true }).fill("Ridge-Paper-42");
    await reg.getByRole("button", { name: "Continue" }).click();
    await reg.waitForURL("**/login/verify");
    await typeCode(reg, await lastCode("email", "login"));
    await reg.waitForURL("**/owner/batches");
    const strip = reg.getByLabel("Your factory");
    await strip.getByText("Second Test Factory").waitFor();
    await strip.getByText(factoryId, { exact: true }).waitFor();
    if (await reg.getByText(batchId).count()) throw new Error("the new factory can see another factory's batch");
    await newContext.close();
    step(`sign-up: ${factoryId} created after email + SMS codes; sign-in with password + code; sees only its own data`);
    console.log("owner console end-to-end: PASSED");
  } catch (e) {
    await page.screenshot({ path: join(OUT, "failure.png"), fullPage: true }).catch(() => {});
    console.error(`owner console end-to-end: FAILED (screenshot: frontend/e2e/output/failure.png)\n${e.stack ?? e}`);
    process.exitCode = 1;
  } finally {
    shuttingDown = true;
    await page.close().catch(() => {});
    await context.close().catch(() => {});
    await browser.close().catch(() => {});
  }
  return data;
}

// playwright-core can reject an internal "target closed" promise while the browser shuts down;
// ignore exactly that, and only during shutdown, so a passing run exits 0.
let shuttingDown = false;
process.on("unhandledRejection", (e) => {
  if (shuttingDown && e?.name === "TargetClosedError") return;
  console.error(e);
  process.exitCode = 1;
});

let dataDir = null;
try {
  dataDir = await run();
} catch (e) {
  console.error(e);
  process.exitCode = 1;
} finally {
  for (const p of procs) p.kill();
  // the backend held the database open: delete its folder only after it has stopped
  await new Promise((r) => setTimeout(r, 1000));
  if (dataDir) {
    try { rmSync(dataDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 }); } catch { /* temp folder: harmless */ }
  }
}
