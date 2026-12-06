import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getSession } from "../lib/session";
import { mockApi } from "../test/mockApi";
import { LoginPage, LoginVerifyPage } from "./Login";
import { OtpInput, passwordProblems } from "./parts";
import { ForgotPage, ForgotVerifyPage, ResetPasswordPage } from "./Recovery";
import { RegisterPage, RegisterSuccessPage, validate, VerifyContactPage } from "./Register";

const FUTURE = { v7_startTransition: true, v7_relativeSplatPath: true };
const now = () => Math.floor(Date.now() / 1000);

function challenge(purpose: string, channel = "email", extra = {}) {
  return { otp_required: true, challenge_id: `ch-${purpose}-${channel}`, purpose, channel,
           destination: channel === "email" ? "o••••1@factory1.example" : "+91 ••••••3211",
           expires_at: now() + 600, resend_after: now() + 30, other_channel: channel === "email" ? "sms" : "email",
           dev_delivery: false, ...extra };
}

const TOKEN = { access_token: "tok", token_type: "bearer", expires_at: now() + 3600, role: "owner",
                unit_id: "UNIT-001", user_id: "unit-001-owner", name: "owner1" };

function app(start: string) {
  return render(
    <MemoryRouter initialEntries={[start]} future={FUTURE}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/login/verify" element={<LoginVerifyPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/register/verify-email" element={<VerifyContactPage which="email" />} />
        <Route path="/register/verify-mobile" element={<VerifyContactPage which="mobile" />} />
        <Route path="/register/success" element={<RegisterSuccessPage />} />
        <Route path="/forgot-password" element={<ForgotPage />} />
        <Route path="/forgot-password/verify" element={<ForgotVerifyPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/owner/batches" element={<p>OWNER HOME</p>} />
        <Route path="/operator" element={<p>OPERATOR HOME</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

function pasteCode(code: string) {
  const first = screen.getByLabelText("Digit 1 of 6");
  fireEvent.paste(first, { clipboardData: { getData: () => code } });
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

describe("code boxes", () => {
  function Harness({ onComplete }: { onComplete: (v: string) => void }) {
    const [v, setV] = useState("");
    return <><OtpInput value={v} onChange={setV} onComplete={onComplete} /><output>{v}</output></>;
  }

  it("move focus as digits are typed, accept a paste, and step back on backspace", () => {
    const done = vi.fn();
    render(<Harness onComplete={done} />);
    const boxes = screen.getAllByRole("textbox");
    expect(boxes).toHaveLength(6);
    expect(document.activeElement).toBe(boxes[0]);
    fireEvent.change(boxes[0], { target: { value: "4" } });
    expect(document.activeElement).toBe(boxes[1]);
    fireEvent.change(boxes[1], { target: { value: "x" } }); // letters are ignored
    expect(screen.getByText("4", { selector: "output" })).toBeTruthy();
    fireEvent.keyDown(boxes[1], { key: "Backspace" });
    expect(document.activeElement).toBe(boxes[0]);
    fireEvent.paste(boxes[0], { clipboardData: { getData: () => "12 34 56" } });
    expect(done).toHaveBeenCalledWith("123456");
  });
});

describe("password rules", () => {
  it("match the server's", () => {
    expect(passwordProblems("Steel-Press-42")).toEqual([]);
    expect(passwordProblems("short1A")).toContain("at least 10 characters");
    expect(passwordProblems("alllowercaseletters")).toContain("three of: lower-case, capital, digit, symbol");
    expect(passwordProblems("Owner1-Factory-9", ["owner1"])).toContain("not your username or email name");
  });
});

describe("sign in", () => {
  it("asks for the code after the password, then opens the owner's dashboard", async () => {
    const calls = mockApi({
      "POST /auth/login": challenge("login"),
      "POST /auth/verify-otp": TOKEN,
    });
    app("/login");
    fireEvent.change(screen.getByLabelText("Username or email"), { target: { value: "owner1" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Steel-Press-42" } });
    fireEvent.click(screen.getByLabelText(/Remember me/));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Enter your sign-in code")).toBeTruthy();
    expect(screen.getByText("o••••1@factory1.example")).toBeTruthy();
    expect(calls.find((c) => c.path === "/auth/login")!.body)
      .toEqual({ identifier: "owner1", password: "Steel-Press-42", remember_me: true, channel: "email" });
    pasteCode("123456");
    expect(await screen.findByText("OWNER HOME")).toBeTruthy();
    expect(calls.find((c) => c.path === "/auth/verify-otp")!.body).toEqual({ challenge_id: "ch-login-email", code: "123456" });
    expect(getSession()?.unit_id).toBe("UNIT-001");
    expect(localStorage.getItem("inspect-chain.session")).toContain("UNIT-001"); // remembered
  });

  it("shows the password and keeps the unit-code login for operators", async () => {
    mockApi({ "POST /auth/login": { ...TOKEN, role: "operator", name: "ravi" } });
    app("/login");
    const pw = screen.getByLabelText("Password") as HTMLInputElement;
    expect(pw.type).toBe("password");
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(pw.type).toBe("text");
    fireEvent.click(screen.getByRole("tab", { name: "Operator login" }));
    fireEvent.change(screen.getByLabelText("Unit code"), { target: { value: "UNIT-001" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "ravi" } });
    fireEvent.change(screen.getByLabelText("Password or PIN"), { target: { value: "4321" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByText("OPERATOR HOME")).toBeTruthy();
    expect(sessionStorage.getItem("inspect-chain.session")).toContain("ravi"); // not remembered
  });

  it("explains a wrong code and keeps the user on the code screen", async () => {
    mockApi({
      "POST /auth/login": challenge("login"),
      "POST /auth/verify-otp": () => ({ status: 422, json: { error: { code: "OTP_INVALID", message: "that code is not right (4 attempts left)", details: { attempts_left: 4 } } } }),
    });
    app("/login");
    fireEvent.change(screen.getByLabelText("Username or email"), { target: { value: "owner1" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Steel-Press-42" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await screen.findByText("Enter your sign-in code");
    pasteCode("000000");
    expect(await screen.findByText("That code is not right (4 attempts left)")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Send a new code in \d+s/ })).toBeTruthy();
    expect(getSession()).toBeNull();
  });
});

describe("registration", () => {
  const good = {
    "reg-factory_name": "Sharma Textiles", "reg-owner_full_name": "Asha Sharma", "reg-username": "asha",
    "reg-email": "asha@sharma.example", "reg-mobile": "+91 98765 43210", "reg-password": "Steel-Press-42",
    "reg-confirm": "Steel-Press-42", "reg-address": "Plot 4, Peenya, Bengaluru",
  };

  function fill(values: Record<string, string>) {
    for (const [id, v] of Object.entries(values)) fireEvent.change(document.getElementById(id)!, { target: { value: v } });
    fireEvent.change(document.getElementById("reg-category")!, { target: { value: "textiles_garments" } });
  }

  it("validates fields before sending anything", () => {
    const calls = mockApi({});
    app("/register");
    fireEvent.click(screen.getByRole("button", { name: "Create account and send codes" }));
    expect(screen.getByText("Check the highlighted fields.")).toBeTruthy();
    expect(screen.getByText("Include the country code, e.g. +91 98765 43210.")).toBeTruthy();
    expect(calls.filter((c) => c.path.startsWith("/auth"))).toHaveLength(0);
    expect(validate({ factory_name: "A", owner_full_name: "B", username: "x", email: "bad", mobile: "98765",
                      password: "a", confirm_password: "b", address: "", category: "" })).toHaveProperty("confirm_password");
  });

  it("shows a duplicate next to its field", async () => {
    mockApi({ "POST /auth/register": () => ({ status: 409, json: { error: { code: "DUPLICATE_REQUEST", message: "this email is already registered", details: { field: "email" } } } }) });
    app("/register");
    fill(good);
    fireEvent.click(screen.getByRole("button", { name: "Create account and send codes" }));
    expect(await screen.findByText("This email is already registered")).toBeTruthy();
    expect(document.getElementById("reg-email")!.getAttribute("aria-invalid")).toBe("true");
  });

  it("goes through both codes to the factory ID", async () => {
    const reg = { registration_id: "REG-1", expires_at: now() + 1800, email: challenge("register_email"),
                  mobile: challenge("register_mobile", "sms", { other_channel: null, dev_delivery: true }) };
    const status = { registration_id: "REG-1", factory_name: "Sharma Textiles", username: "asha", factory_id: null,
                     email_verified: true, mobile_verified: false, activated: false };
    const calls = mockApi({
      "POST /auth/register": () => ({ status: 201, json: reg }),
      "POST /auth/verify-email": status,
      "POST /auth/verify-mobile": { ...status, mobile_verified: true, activated: true, factory_id: "UNIT-007" },
    });
    app("/register");
    fill(good);
    fireEvent.click(screen.getByRole("button", { name: "Create account and send codes" }));
    expect(await screen.findByText("Confirm your email address")).toBeTruthy();
    pasteCode("111111");
    expect(await screen.findByText("Confirm your mobile number")).toBeTruthy();
    expect(screen.getByText(/written to the server log/)).toBeTruthy(); // development delivery note
    pasteCode("222222");
    expect(await screen.findByText("Your factory account is ready")).toBeTruthy();
    expect(screen.getByText("UNIT-007")).toBeTruthy();
    const sent = calls.find((c) => c.path === "/auth/register")!.body as Record<string, string>;
    expect(sent.username).toBe("asha");
    expect(sent.category).toBe("textiles_garments");
  });
});

describe("password recovery", () => {
  it("code, then a strong new password, then back to sign in", async () => {
    const calls = mockApi({
      "POST /auth/forgot-password": { ...challenge("reset"), destination: "your registered email" },
      "POST /auth/verify-otp": { reset_token: "reset-tok-123", expires_at: now() + 600 },
      "POST /auth/reset-password": { ok: true, message: "Password changed. Every earlier session has ended: log in with the new password." },
    });
    app("/forgot-password");
    fireEvent.change(screen.getByLabelText("Username or email"), { target: { value: "asha" } });
    fireEvent.click(screen.getByRole("button", { name: "Send code" }));
    expect(await screen.findByText("Enter the reset code")).toBeTruthy();
    pasteCode("333333");
    expect(await screen.findByText("Choose a new password")).toBeTruthy();
    const save = screen.getByRole("button", { name: "Save new password" }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "weak" } });
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "Loom-Shuttle-77" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "Loom-Shuttle-77" } });
    fireEvent.click(save);
    expect(await screen.findByText(/Password changed/)).toBeTruthy();
    expect(screen.getByText("Sign in")).toBeTruthy();
    await waitFor(() => expect(calls.find((c) => c.path === "/auth/reset-password")!.body)
      .toEqual({ reset_token: "reset-tok-123", new_password: "Loom-Shuttle-77", confirm_password: "Loom-Shuttle-77" }));
  });
});
