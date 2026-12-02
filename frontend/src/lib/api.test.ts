import { describe, expect, it, vi } from "vitest";
import { loginAsOwner, mockApi } from "../test/mockApi";
import { api, ApiError, notAvailable } from "./api";
import { getSession, SESSION_EXPIRED } from "./session";

describe("api client", () => {
  it("sends the bearer token and parses the error shape", async () => {
    loginAsOwner();
    const calls = mockApi({
      "POST /batches/B-1/complete": () => ({ status: 409, json: { error: { code: "PENDING_SCANS", message: "2 scan(s) still wait", details: { pending: ["a", "b"] } } } }),
    });
    const err = await api.complete("B-1").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code, err.message]).toEqual([409, "PENDING_SCANS", "2 scan(s) still wait"]);
    expect(err.details).toEqual({ pending: ["a", "b"] });
    expect(calls[0]).toMatchObject({ method: "POST", path: "/batches/B-1/complete" });
    const init = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0][1];
    expect(init.headers.Authorization).toBe("Bearer t");
  });

  it("clears the session and signals expiry on 401", async () => {
    loginAsOwner();
    const onExpired = vi.fn();
    window.addEventListener(SESSION_EXPIRED, onExpired);
    mockApi({ "GET /batches": () => ({ status: 401, json: { error: { code: "UNAUTHENTICATED", message: "token expired" } } }) });
    await expect(api.batches()).rejects.toThrow("token expired");
    expect(getSession()).toBeNull();
    expect(onExpired).toHaveBeenCalled();
    window.removeEventListener(SESSION_EXPIRED, onExpired);
  });

  it("does not send a token on login", async () => {
    loginAsOwner();
    mockApi({ "POST /auth/login": { access_token: "x" } });
    await api.login("U-01", "owner", "pw");
    const init = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0][1];
    expect(init.headers.Authorization).toBeUndefined();
  });

  it("tells a teammate's missing endpoint apart from a real not-found", () => {
    expect(notAvailable(new ApiError(404, "HTTP_404", "Not Found"))).toBe(true);
    expect(notAvailable(new ApiError(501, "NOT_IMPLEMENTED", "not shipped"))).toBe(true);
    expect(notAvailable(new ApiError(404, "NOT_FOUND", "batch B-9 not found"))).toBe(false);
  });

  it("reports an unreachable server clearly", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(api.health()).rejects.toMatchObject({ code: "NETWORK" });
  });
});
