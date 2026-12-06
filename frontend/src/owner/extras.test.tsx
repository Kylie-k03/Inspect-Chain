import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { spokenKey } from "../operator/Operator";
import type { ScanResponse } from "../operator/api";
import { loginAsOwner, mockApi } from "../test/mockApi";
import { Lookup } from "./Lookup";
import { DraftFromText } from "./Rules";

const FUTURE = { v7_startTransition: true, v7_relativeSplatPath: true };

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  loginAsOwner();
});

describe("draft rules from the buyer's text", () => {
  const DRAFT = {
    source: "template", source_sha256: "c".repeat(64), allowed_defect_types: ["stain", "tear", "scratch", "crease"],
    rules: [
      { defect_type: "stain", action: "reject", max_area_pct: "2.500000", max_count: null, quote: "Stains over 2.5% rejected",
        status: "ready", problems: [] },
      { defect_type: "tear", action: null, max_area_pct: "1.000000", max_count: null, quote: "Tears larger than 1%",
        status: "owner_must_enter", problems: ["the text does not say what to do (reject, hold for review or accept)"] },
    ],
    ready_rules: [{ defect_type: "stain", action: "reject", max_area_pct: "2.500000", max_count: null, source: "buyer" }],
    notes: [], draft_only: true,
  };

  it("shows ready and must-enter rules and hands only the ready ones (with the same text) to the editor", async () => {
    const calls = mockApi({ "POST /products/P-01/rule-draft": DRAFT });
    let used: { rules: unknown[]; text: string } | null = null;
    render(<DraftFromText productId="P-01" onUse={(rules, text) => { used = { rules, text }; }} />);
    fireEvent.change(screen.getByLabelText("Buyer specification"), { target: { value: "Stains over 2.5% rejected. Tears larger than 1%." } });
    fireEvent.click(screen.getByRole("button", { name: "Draft rules" }));
    expect(await screen.findByText("✓ ready")).toBeTruthy();
    expect(screen.getByText("You must enter this rule:")).toBeTruthy();
    expect(screen.getByText(/1 rule\(s\) need you/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ source_text: "Stains over 2.5% rejected. Tears larger than 1%." });
    fireEvent.click(screen.getByRole("button", { name: "Use the 1 ready rule(s)" }));
    expect(used).toEqual({ rules: DRAFT.ready_rules, text: "Stains over 2.5% rejected. Tears larger than 1%." });
  });
});

describe("lookup", () => {
  it("searches by lot and links each result to its batch", async () => {
    const calls = mockApi({
      "GET /lookup/scans": { query: "LOT-7", truncated: false, results: [{
        serial_id: "B-001-0003", batch_id: "B-001", lot_id: "LOT-7", batch_status: "signed", timestamp: "2026-12-01T09:14:03.120Z",
        operator_id: "op3", ai_verdict: "fail", final_verdict: "pass", detector_score: "0.620000", defect_type: null,
        severity_pct: "0.000000", thumbnail: null }] },
    });
    render(<MemoryRouter future={FUTURE}><Lookup /></MemoryRouter>);
    fireEvent.click(screen.getByLabelText(/Lot code/));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: " LOT-7 " } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("1 scan(s) for “LOT-7”")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open batch" }).getAttribute("href")).toBe("/owner/batches/B-001");
    expect(screen.getByText("no photo")).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.path === "/lookup/scans")).toBe(true));
  });
});

describe("spoken prompts", () => {
  const scan = (verdict: string, messages: string[] = []) => ({ verdict, messages } as unknown as ScanResponse);
  it("say the verdict, or the reason a photo was rejected", () => {
    expect(spokenKey(scan("pass"))).toBe("verdict_pass");
    expect(spokenKey(scan("unsure"))).toBe("verdict_unsure");
    expect(spokenKey(scan("rejected_frame", ["Too dark: add light or move closer to the lamp"]))).toBe("msg_dark");
    expect(spokenKey(scan("rejected_frame", ["something new"]))).toBe("verdict_rejected");
  });
});
