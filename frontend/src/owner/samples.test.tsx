import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { loginAsOwner, mockApi } from "../test/mockApi";
import { SamplesStep } from "./Samples";

const sample = (i: number) => ({ sample_id: `S-${i}`, image_sha256: "a".repeat(64), status: "active", kept: false,
                                 created_at: "2026-12-01T09:00:00.000Z" });
const T = { model_version: "pm-abc", threshold_pass: "0.925055", threshold_unsure: "1.220750", status: "provisional",
            n_samples: 12, heldout_max: "0.895486", heldout_median: "0.316611", margin: "0.029569", band: "0.289437",
            computed_at: "2026-12-01T09:30:00.000Z", warning: null };

describe("Samples step", () => {
  it("says the vision service is not running yet when the stub answers 501", async () => {
    loginAsOwner();
    mockApi({ "GET /products/P-01/samples": () => ({ status: 501, json: { error: { code: "NOT_IMPLEMENTED", message: "x", details: null } } }) });
    render(<SamplesStep productId="P-01" roiSet />);
    expect(await screen.findByText(/come from the vision service/)).toBeTruthy();
  });

  it("asks for the region first", async () => {
    loginAsOwner();
    mockApi({ "GET /products/P-01/samples": [], "GET /products/P-01/samples/health": [], "GET /products/P-01/model": [] });
    render(<SamplesStep productId="P-01" roiSet={false} />);
    expect(await screen.findByText(/Save the inspection region first/)).toBeTruthy();
  });

  it("shows flags with keep/remove and builds the model", async () => {
    loginAsOwner();
    const calls = mockApi({
      "GET /products/P-01/samples": Array.from({ length: 12 }, (_, i) => sample(i)),
      "GET /products/P-01/samples/health": [{ sample_id: "S-3", reason: "near_duplicate", detail: "the same photo was added twice",
                                               heldout_score: null, robust_z: null, duplicate_of: "S-1" }],
      "GET /products/P-01/model": [],
      "POST /products/P-01/samples/S-3/decision": sample(3),
      "POST /products/P-01/model": T,
      "GET /products/P-01/drift": { status: "watch", message: "Good items are scoring closer to the PASS limit than at setup.",
                                    recent_passed: 30, recent_median: "0.700000", heldout_median: "0.316611", threshold_pass: "0.925055" },
    });
    render(<SamplesStep productId="P-01" roiSet />);
    expect(await screen.findByText(/same photo was added twice \(same as S-1\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/S-3/decision"))).toBe(true));
    expect(calls.find((c) => c.path.endsWith("/S-3/decision"))!.body).toEqual({ action: "remove" });

    fireEvent.click(screen.getByRole("button", { name: "Build model and calibrate" }));
    expect(await screen.findByText("0.925055")).toBeTruthy();
    expect(screen.getByText(/from 12 samples/)).toBeTruthy();
    expect(await screen.findByText(/Model health: Good items are scoring closer/)).toBeTruthy();
  });

  it("lists photos the quality check refused, with its instructions", async () => {
    loginAsOwner();
    mockApi({
      "GET /products/P-01/samples": [], "GET /products/P-01/samples/health": [], "GET /products/P-01/model": [],
      "POST /products/P-01/samples": () => ({ status: 422, json: { error: { code: "GATE_FAILED", message: "the sample photo did not pass the quality check",
        details: { messages: ["Gray card not visible: keep it in its corner of the frame"] } } } }),
    });
    render(<SamplesStep productId="P-01" roiSet />);
    const input = await screen.findByLabelText("Good sample photos");
    fireEvent.change(input, { target: { files: [new File(["x"], "a.jpg", { type: "image/jpeg" })] } });
    expect(await screen.findByText("a.jpg: Gray card not visible: keep it in its corner of the frame")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Build model and calibrate" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
