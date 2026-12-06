// Routes. Owner: P2 (shell). /operator: operator screen; /buyer: buyer pages from the magic link.
import { useEffect, type ReactNode } from "react";
import { Navigate, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { getBuyerToken } from "./lib/buyer";
import { getSession, SESSION_EXPIRED } from "./lib/session";
import { Approvals } from "./owner/Approvals";
import { Batches } from "./owner/Batches";
import { Dashboard } from "./owner/Dashboard";
import { HistoryPage } from "./owner/HistoryPage";
import { Lookup } from "./owner/Lookup";
import { Rules } from "./owner/Rules";
import { Setup } from "./owner/Setup";
import { SignOffPage } from "./owner/SignOff";
import { OwnerLayout } from "./shared/Layout";
import { Login } from "./shared/Login";
import { ReportView } from "./shared/ReportView";
import { LoginVerifyPage } from "./auth/Login";
import { ForgotPage, ForgotVerifyPage, ResetPasswordPage } from "./auth/Recovery";
import { RegisterPage, RegisterSuccessPage, VerifyContactPage } from "./auth/Register";
import { BuyerApp } from "./buyer/BuyerApp";
import { OperatorApp } from "./operator/Operator";

function RequireOwner({ children }: { children: ReactNode }) {
  const s = getSession();
  if (!s) return <Navigate to="/login" replace />;
  if (s.role !== "owner") {
    return <main className="page"><p className="error">This console is for unit owners. Operators use the scan screen.</p></main>;
  }
  return <>{children}</>;
}

function OwnerReport() {
  const { batchId = "" } = useParams();
  return <ReportView batchId={batchId} backTo={`/owner/batches/${batchId}`} backLabel="Back to the batch" />;
}

/** Where an unknown address goes: the console, the buyer's page, or the sign-in page. */
function home(): string {
  if (getSession()) return "/owner/batches";
  return getBuyerToken() ? "/buyer" : "/login";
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
        <Route path="batches/:batchId/report" element={<OwnerReport />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="history/:productId" element={<HistoryPage />} />
        <Route path="lookup" element={<Lookup />} />
        <Route path="approvals" element={<Approvals />} />
      </Route>
      <Route path="/operator/*" element={<OperatorApp />} />
      <Route path="/buyer/*" element={<BuyerApp />} />
      <Route path="*" element={<Navigate to={home()} replace />} />
    </Routes>
  );
}
