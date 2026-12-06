import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { LoginPage } from "../auth/Login";
import { captureBuyerToken, getBuyerToken } from "../lib/buyer";
import { getSession } from "../lib/session";
import { ReportView } from "../shared/ReportView";
import { loginAsOwner, mockApi } from "../test/mockApi";
import { BuyerApp } from "./BuyerApp";

const FUTURE = { v7_startTransition: true, v7_relativeSplatPath: true };

const PORTAL = {
  batch_id: "B-014", lot_id: "LOT-2026-11-014", product_id: "P01", status: "signed", seeded: true,
  signed_at: "2026-11-26T17:30:00.000Z", key_fingerprint: "B4789E9C48E73079", root: "a".repeat(64),
  decision: "hold", reasons: ["defect rate 10.0% (10 of 100) above limit 5.0%"],
  figures: { batch_size: 100, scanned: 100, passed: 90, failed: 10, defect_rate: "0.100000", coverage: "1.000000" },
  rescans: 0, latest_rescan: null, my_outcome: null,
  links: { report_pdf: "/batches/B-014/report", report_html: "/batches/B-014/report?format=html",
           bundle: "/batches/B-014/bundle", rescans: "/batches/B-014/rescans", rescan: "/batches/B-014/rescan",
           history: "/batches/B-014/history" },
};

function buyer(start = "/buyer") {
  return render(
    <MemoryRouter initialEntries={[start]} future={FUTURE}>
      <Routes>
        <Route path="/buyer/*" element={<BuyerApp />} />
        <Route path="/login" element={<LoginPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("buyer token", () => {
  it("is taken from the link once, kept for the tab, and removed from the address bar", () => {
    window.history.replaceState(null, "", "/buyer#token=secret-link-token");
    expect(captureBuyerToken()).toBe("secret-link-token");
    expect(window.location.hash).toBe("");
    expect(window.location.href).not.toContain("secret-link-token");
    expect(getBuyerToken()).toBe("secret-link-token");
    expect(getSession()).toBeNull(); // never mixed with a staff session
  });

  it("is sent on buyer calls, and a 401 shows the expired-link page", async () => {
    window.history.replaceState(null, "", "/buyer#token=old-token");
    const calls = mockApi({ "GET /buyer/portal": () => ({ status: 401, json: { error: { code: "UNAUTHENTICATED", message: "expired" } } }) });
    buyer();
    expect(await screen.findByRole("heading", { name: "This link has expired or is not valid" })).toBeTruthy();
    expect(calls.find((c) => c.path === "/buyer/portal")?.auth).toBe("Bearer old-token");
    expect(getBuyerToken()).toBeNull();
  });

  it("without any link the buyer is told to ask the supplier", () => {
    mockApi({});
    buyer();
    expect(screen.getByText(/Ask the supplier to send you a new link/)).toBeTruthy();
  });
});

describe("buyer portal", () => {
  beforeEach(() => window.history.replaceState(null, "", "/buyer#token=tok"));

  it("shows the signed summary, the decision and every way onward", async () => {
    mockApi({ "GET /buyer/portal": PORTAL, "GET /batches/B-014/disputes": [], "GET /health": { demo_mode: false } });
    buyer();
    expect(await screen.findByRole("heading", { name: /Batch B-014/ })).toBeTruthy();
    expect(screen.getByText("SEEDED demo batch: not real inspections.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Supplier's decision: HOLD" })).toBeTruthy();
    expect(screen.getByText("defect rate 10.0% (10 of 100) above limit 5.0%")).toBeTruthy();
    expect(screen.getByRole("link", { name: "View report" }).getAttribute("href")).toBe("/buyer/report");
    expect(screen.getByRole("link", { name: "Re-scan received items" }).getAttribute("href")).toBe("/buyer/rescan");
    expect(screen.getByRole("link", { name: "Quality history" }).getAttribute("href")).toBe("/buyer/history");
    expect(screen.getByRole("button", { name: "Download PDF" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Download bundle.json" })).toBeTruthy();
  });

  it("records accept or reject with notes, then shows the decision", async () => {
    let portal: Omit<typeof PORTAL, "my_outcome"> & { my_outcome: unknown } = PORTAL;
    const calls = mockApi({
      "GET /buyer/portal": () => ({ json: portal }),
      "GET /batches/B-014/disputes": [],
      "POST /batches/B-014/outcome": (body: unknown) => {
        portal = { ...PORTAL, my_outcome: { id: 1, batch_id: "B-014", ...(body as object), by: "buyer", created_at: "2026-12-07T10:00:00.000Z" } };
        return { status: 201, json: portal.my_outcome };
      },
    });
    buyer();
    fireEvent.change(await screen.findByLabelText("Notes (optional)"), { target: { value: "3 cartons wet" } });
    fireEvent.click(screen.getByRole("button", { name: "Reject batch" }));
    await screen.findByRole("button", { name: "Change decision" });
    expect(screen.getByRole("region", { name: "Your decision" }).textContent).toContain("You rejected this batch on 2026-12-07");
    const post = calls.find((c) => c.method === "POST" && c.path === "/batches/B-014/outcome");
    expect(post?.body).toEqual({ decision: "rejected", notes: "3 cartons wet" });
    expect(post?.auth).toBe("Bearer tok");
    expect(screen.getByRole("button", { name: "Change decision" })).toBeTruthy();
  });

  it("reports a problem with an optional item", async () => {
    const disputes: unknown[] = [];
    const calls = mockApi({
      "GET /buyer/portal": PORTAL,
      "GET /batches/B-014/disputes": () => ({ json: disputes }),
      "POST /batches/B-014/disputes": (body: unknown) => {
        const d = { id: 1, batch_id: "B-014", status: "open", opened_by: "buyer", created_at: "2026-12-07T10:00:00.000Z", ...(body as object) };
        disputes.push(d);
        return { status: 201, json: d };
      },
    });
    buyer();
    fireEvent.click(await screen.findByRole("button", { name: "Report a problem" }));
    fireEvent.change(screen.getByLabelText("What is wrong?"), { target: { value: "crushed carton" } });
    fireEvent.change(screen.getByLabelText(/Item serial number/), { target: { value: "B014-0007" } });
    fireEvent.click(screen.getByRole("button", { name: "Send to the supplier" }));
    expect(await screen.findByText(/crushed carton/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ description: "crushed carton", serial_id: "B014-0007" });
  });

  it("an unsigned batch says it is not ready yet", async () => {
    mockApi({ "GET /buyer/portal": () => ({ status: 409, json: { error: { code: "BAD_TRANSITION", message: "not signed" } } }) });
    buyer();
    expect(await screen.findByRole("heading", { name: "Not ready yet" })).toBeTruthy();
  });

  it("opens the report on the page with the buyer's token", async () => {
    const calls = mockApi({ "GET /buyer/portal": PORTAL, "GET /batches/B-014/report": { text: "<h1>Inspection report</h1>" } });
    buyer("/buyer/report");
    const frame = await screen.findByTitle("Inspection report for batch B-014");
    expect(frame.getAttribute("sandbox")).toBe("");
    expect(frame.getAttribute("srcdoc")).toContain("Inspection report");
    expect(calls.find((c) => c.path === "/batches/B-014/report")?.auth).toBe("Bearer tok");
    expect(screen.getByRole("link", { name: "Back to the batch" }).getAttribute("href")).toBe("/buyer");
  });
});

describe("owner report view", () => {
  it("uses the staff session and says when a batch is not signed", async () => {
    loginAsOwner();
    const calls = mockApi({ "GET /batches/B-001/report": () => ({ status: 409, json: { error: { code: "BAD_TRANSITION", message: "x" } } }) });
    render(
      <MemoryRouter future={FUTURE}>
        <ReportView batchId="B-001" backTo="/owner/batches/B-001" backLabel="Back to the batch" />
      </MemoryRouter>,
    );
    expect(await screen.findByText("This batch is not signed yet, so it has no report.")).toBeTruthy();
    await waitFor(() => expect(calls[0]?.auth).toBe("Bearer t"));
  });
});

describe("sign-in page", () => {
  it("tells buyers to use their link, and offers the way back when this tab has one", () => {
    mockApi({});
    const { unmount } = render(<MemoryRouter future={FUTURE}><LoginPage /></MemoryRouter>);
    expect(screen.getByText(/open the link in the message your supplier sent you/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Back to your batch" })).toBeNull();
    unmount();
    sessionStorage.setItem("inspect-chain.buyer-token", "tok");
    render(<MemoryRouter future={FUTURE}><LoginPage /></MemoryRouter>);
    expect(screen.getByRole("link", { name: "Back to your batch" }).getAttribute("href")).toBe("/buyer");
  });
});
