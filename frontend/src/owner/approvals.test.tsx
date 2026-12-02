import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { loginAsOwner, mockApi } from "../test/mockApi";
import { Approvals } from "./Approvals";

const BEFORE = { model_version: "pm-old", threshold_pass: "0.900000", threshold_unsure: "1.200000", status: "provisional" };
const AFTER = { ...BEFORE, model_version: "pm-new", threshold_pass: "0.950000", n_samples: 11, heldout_max: "0.930000", warning: null };
const NEW_MODEL = { approval_id: "AP-2", kind: "new_model", status: "pending", product_id: "P-01",
                    title: "Use a new model for P-01", detail: "5 new good samples were approved since the current model.",
                    created_at: "x", payload: { before: BEFORE, after: null, new_samples: 5 } };
const SAMPLE = { approval_id: "AP-1", kind: "add_sample", status: "pending", product_id: "P-01",
                 title: "Add scan B-001-0004 as a good sample", detail: "The detector said FAIL (score 0.7); the operator judged it good.",
                 created_at: "x", payload: {} };

describe("Approvals", () => {
  it("previews a new model's thresholds before approving it", async () => {
    loginAsOwner();
    const calls = mockApi({
      "GET /approvals": [NEW_MODEL],
      "POST /approvals/AP-2/preview": { ...NEW_MODEL, payload: { ...NEW_MODEL.payload, after: AFTER } },
    });
    render(<Approvals />);
    expect(await screen.findByText("Use a new model for P-01")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Preview the new thresholds" }));
    expect(await screen.findByText("pm-new")).toBeTruthy();
    expect(screen.getByText("pm-old")).toBeTruthy();
    expect(calls.some((c) => c.path.endsWith("/approve"))).toBe(false);
  });

  it("approves a proposed sample and reloads the queue", async () => {
    loginAsOwner();
    let done = false;
    const calls = mockApi({
      "GET /approvals": () => ({ json: done ? [] : [SAMPLE] }),
      "POST /approvals/AP-1/approve": () => { done = true; return { json: { ...SAMPLE, status: "approved" } }; },
    });
    render(<Approvals />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Nothing waiting for approval.")).toBeTruthy();
    await waitFor(() => expect(calls.filter((c) => c.path === "/approvals").length).toBe(2));
  });
});
