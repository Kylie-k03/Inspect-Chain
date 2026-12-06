// Routes. Owner: P2 (shell). /operator belongs to P1, /buyer to P3: replace the placeholders.
import { useEffect, type ReactNode } from "react";
import { Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { getSession, SESSION_EXPIRED } from "./lib/session";
import { Approvals } from "./owner/Approvals";
import { Batches } from "./owner/Batches";
import { Dashboard } from "./owner/Dashboard";
import { Rules } from "./owner/Rules";
import { Setup } from "./owner/Setup";
import { SignOffPage } from "./owner/SignOff";
import { DemoBanner, OwnerLayout } from "./shared/Layout";
import { Login } from "./shared/Login";
import { LoginVerifyPage } from "./auth/Login";
import { ForgotPage, ForgotVerifyPage, ResetPasswordPage } from "./auth/Recovery";
import { RegisterPage, RegisterSuccessPage, VerifyContactPage } from "./auth/Register";
import { OperatorApp } from "./operator/Operator";

function RequireOwner({ children }: { children: ReactNode }) {
  const s = getSession();
  if (!s) return <Navigate to="/login" replace />;
  if (s.role !== "owner") {
    return <main className="page"><p className="error">This console is for unit owners. Operators use the scan screen.</p></main>;
  }
  return <>{children}</>;
}

function Placeholder({ title, owner }: { title: string; owner: string }) {
  return (
    <>
      <DemoBanner />
      <main className="page"><h1>{title}</h1><p className="note">This screen is built by {owner}.</p></main>
    </>
  );
}

export function App() {
  const navigate = useNavigate();
  useEffect(() => {
    const onExpired = () => navigate("/login", { replace: true });
    window.addEventListener(SESSION_EXPIRED, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED, onExpired);
  }, [navigate]);

  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/login/verify" element={<LoginVerifyPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/register/verify-email" element={<VerifyContactPage which="email" />} />
      <Route path="/register/verify-mobile" element={<VerifyContactPage which="mobile" />} />
      <Route path="/register/success" element={<RegisterSuccessPage />} />
      <Route path="/forgot-password" element={<ForgotPage />} />
      <Route path="/forgot-password/verify" element={<ForgotVerifyPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/owner" element={<RequireOwner><OwnerLayout /></RequireOwner>}>
        <Route index element={<Navigate to="batches" replace />} />
        <Route path="setup" element={<Setup />} />
        <Route path="rules" element={<Rules />} />
        <Route path="batches" element={<Batches />} />
        <Route path="batches/:batchId" element={<Dashboard />} />
        <Route path="batches/:batchId/sign" element={<SignOffPage />} />
        <Route path="approvals" element={<Approvals />} />
      </Route>
      <Route path="/operator/*" element={<OperatorApp />} />
      <Route path="/buyer/*" element={<Placeholder title="Buyer portal" owner="P3 (buyer screens)" />} />
      <Route path="*" element={<Navigate to={getSession() ? "/owner/batches" : "/login"} replace />} />
    </Routes>
  );
}
