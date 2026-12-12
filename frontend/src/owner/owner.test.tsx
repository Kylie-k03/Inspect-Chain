import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { BATCH, dashboard, DISPATCH, loginAsOwner, mockApi } from "../test/mockApi";
import { DemoBanner } from "../shared/Layout";
import { Dashboard } from "./Dashboard";
import { rowsToRules } from "./Rules";
import { SignOffPage } from "./SignOff";

function at(path: string, pattern: string, element: JSX.Element) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes><Route path={pattern} element={element} /></Routes>
    </MemoryRouter>,
  );
}

describe("Dashboard", () => {
  it("shows figures, the decision with its reasons, and only the allowed actions", async () => {
    loginAsOwner();
    mockApi({ "GET /batches/B-001/dashboard": dashboard() });
    at("/owner/batches/B-001", "/owner/batches/:batchId", <Dashboard />);
    expect(await screen.findByText("Dispatch: HOLD")).toBeTruthy();
    expect(screen.getByText("defect rate 25.0% (1 of 4) above limit 5.0%")).toBeTruthy();
    expect(screen.getByText("4 / 4 (100.0%)")).toBeTruthy();
    expect(screen.getByText("75.0%")).toBeTruthy(); // yield
    expect(screen.getByRole("button", { name: "Mark complete" })).toBeTruthy();
    expect(screen.queryByText("Review and sign")).toBeNull();
    expect(screen.queryByRole("button", { name: "Run batch review" })).toBeNull();
    expect(screen.queryByText("Download bundle.json")).toBeNull();
    expect(await screen.findByText(/alert service \(P3\)/)).toBeTruthy(); // P3 route missing
  });

  it("offers nothing that changes a signed batch", async () => {
    loginAsOwner();
    const signed = { ...BATCH, status: "signed", allowed_actions: ["amend", "download"] };
    mockApi({ "GET /batches/B-001/dashboard": dashboard(signed as typeof BATCH) });
    at("/owner/batches/B-001", "/owner/batches/:batchId", <Dashboard />);
    expect(await screen.findByText("Download bundle.json")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Mark complete" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reopen" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Add an amendment" })).toBeTruthy();
  });

  it.each([
    ["lyzr", "Lyzr"], ["cached", "cached"], ["template", "template"], ["stub", "stub"],
  ])("shows the returned %s source and keeps the computed dispatch", async (source, label) => {
    loginAsOwner();
    const calls = mockApi({
      "GET /batches/B-001/dashboard": dashboard({ ...BATCH, status: "complete" }),
      "POST /batches/B-001/review": { summary: "A human reviewed the flagged items.", source },
    });
    at("/owner/batches/B-001", "/owner/batches/:batchId", <Dashboard />);
    const button = await screen.findByRole("button", { name: "Run batch review" });
    expect(calls.some(c => c.path.endsWith("/review"))).toBe(false);
    fireEvent.click(button);
    expect(await screen.findByText("A human reviewed the flagged items.")).toBeTruthy();
    expect(screen.getByText(label)).toBeTruthy();
    expect(screen.getByText("Dispatch: HOLD")).toBeTruthy();
    expect(calls.filter(c => c.method === "POST" && c.path === "/batches/B-001/review")).toHaveLength(1);
  });

  it("labels seeded batches", async () => {
    loginAsOwner();
    mockApi({ "GET /batches/B-001/dashboard": dashboard({ ...BATCH, seeded: true }) });
    at("/owner/batches/B-001", "/owner/batches/:batchId", <Dashboard />);
    expect(await screen.findByText(/SEEDED demo batch/)).toBeTruthy();
  });

  it("shows the label of the batch's pinned thresholds, and nothing when there is none", async () => {
    loginAsOwner();
    const label = "B2: stricter, post-hoc (chosen after the development test), not independently measured";
    mockApi({ "GET /batches/B-001/dashboard": dashboard({ ...BATCH, threshold_label: label } as typeof BATCH) });
    const { unmount } = at("/owner/batches/B-001", "/owner/batches/:batchId", <Dashboard />);
    expect(await screen.findByText(`Thresholds: ${label}`)).toBeTruthy();
    unmount();
    mockApi({ "GET /batches/B-001/dashboard": dashboard() });
    at("/owner/batches/B-001", "/owner/batches/:batchId", <Dashboard />);
    expect(await screen.findByText("Dispatch: HOLD")).toBeTruthy();
    expect(screen.queryByText(/^Thresholds:/)).toBeNull();
  });
});

describe("Sign-off", () => {
  const complete = { ...BATCH, status: "complete", allowed_actions: ["reopen", "sign"] };
  const KEY = { unit_id: "U-01", owner_user_id: "u", public_key: "c".repeat(64), fingerprint: "B4789E9C48E73079",
                fingerprint_display: "B478 9E9C 48E7 3079", created_at: "x" };

  it("needs the password and the lock acknowledgement, warns on HOLD, then shows the result", async () => {
    loginAsOwner();
    const calls = mockApi({
      "GET /batches/B-001": complete,
      "GET /batches/B-001/dispatch": DISPATCH,
      "GET /signoff/key": KEY,
      "POST /batches/B-001/sign": {
        batch_id: "B-001", status: "signed", report: "report builder not available yet", buyer_link: null,
        signature: { algorithm: "ed25519", public_key: "c".repeat(64), fingerprint: "B4789E9C48E73079", value: "d".repeat(128),
                     covers: { root: "a".repeat(64), rules: "b".repeat(64), manifest: "e".repeat(64), lot: "LOT-7" },
                     signed_at: "2026-11-30T11:00:00.000Z" },
        notification: { message_id: "m", status: "no_recipient", to_address: null, subject: "s",
                        body: "Batch root hash: aaaa", attempts: 0, last_error: null, sent_at: null },
      },
    });
    at("/owner/batches/B-001/sign", "/owner/batches/:batchId/sign", <SignOffPage />);
    const button = await screen.findByRole("button", { name: "Sign and lock batch" });
    expect(screen.getByText(/not READY/)).toBeTruthy();
    expect(screen.getByText("B478 9E9C 48E7 3079")).toBeTruthy();
    expect((button as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(screen.getByLabelText("Re-enter your password"), { target: { value: "pw-123456" } });
    expect((button as HTMLButtonElement).disabled).toBe(true); // still needs the acknowledgement
    fireEvent.click(screen.getByRole("checkbox"));
    expect((button as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(button);

    expect(await screen.findByText(/is signed and read-only/)).toBeTruthy();
    expect(screen.getByTestId("root").textContent).toBe("a".repeat(64));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ password: "pw-123456" });
  });

  it("refuses to show the form for a batch that cannot be signed", async () => {
    loginAsOwner();
    mockApi({ "GET /batches/B-001": BATCH, "GET /batches/B-001/dispatch": DISPATCH, "GET /signoff/key": KEY });
    at("/owner/batches/B-001/sign", "/owner/batches/:batchId/sign", <SignOffPage />);
    expect(await screen.findByText(/Only a completed batch can be signed/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign and lock batch" })).toBeNull();
  });

  it("shows the server's refusal without losing the form", async () => {
    loginAsOwner();
    mockApi({
      "GET /batches/B-001": complete, "GET /batches/B-001/dispatch": DISPATCH, "GET /signoff/key": KEY,
      "POST /batches/B-001/sign": () => ({ status: 403, json: { error: { code: "REAUTH_FAILED", message: "password did not match" } } }),
    });
    at("/owner/batches/B-001/sign", "/owner/batches/:batchId/sign", <SignOffPage />);
    fireEvent.change(await screen.findByLabelText("Re-enter your password"), { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Sign and lock batch" }));
    expect(await screen.findByText("password did not match")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sign and lock batch" })).toBeTruthy();
  });
});

describe("rule rows", () => {
  const row = (o: object) => ({ defect_type: "stain", action: "reject" as const, area: "2", count: "", source: "buyer" as const, ...o });
  it("converts limits exactly", () => {
    expect(rowsToRules([row({})]).rules[0]).toEqual(
      { defect_type: "stain", action: "reject", max_area_pct: "2.000000", max_count: null, source: "buyer" });
  });
  it.each([
    [[row({ defect_type: "Stain" })], "lower-case"],
    [[row({}), row({})], "appears twice"],
    [[row({ area: "2.5%" })], "area limit"],
    [[row({ count: "0" })], "count limit"],
    [[], "at least one rule"],
  ])("reports problems", (rows, text) => {
    expect(rowsToRules(rows).problems.join(" ")).toContain(text);
  });
});

describe("Demo banner", () => {
  it("appears only in demo mode", async () => {
    mockApi({ "GET /health": { status: "ok", version: "0.1.0", env: "demo", demo_mode: true, stubs: {} } });
    const { unmount } = render(<DemoBanner />);
    expect(await screen.findByText(/DEMO MODE/)).toBeTruthy();
    unmount();
    mockApi({ "GET /health": { status: "ok", version: "0.1.0", env: "dev", demo_mode: false, stubs: {} } });
    render(<DemoBanner />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.queryByText(/DEMO MODE/)).toBeNull();
  });
});
