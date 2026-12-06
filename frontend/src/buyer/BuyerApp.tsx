// Buyer side of the app: everything a buyer reaches from the supplier's link. Owner: P3, R-32.
//
//   /buyer#token=...   the link from the sign-off message: the token is kept for this tab and
//                      removed from the address bar (lib/buyer.ts), then the portal opens
//   /buyer             portal: summary, report, bundle, decision, re-scan, history, problems
//   /buyer/report      the report on the page, with Download PDF
//   /buyer/rescan      re-scan received items (Rescan.tsx)
//   /buyer/history     this product's quality history (History.tsx)
// No token, or an expired / withdrawn link: a page that says to ask the supplier for a new link.
import { useEffect, useState, type ReactNode } from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { BUYER_EXPIRED, captureBuyerToken } from "../lib/buyer";
import { DemoBanner } from "../shared/Layout";
import { ReportView } from "../shared/ReportView";
import { ErrorNote, Note, useAsync } from "../shared/ui";
import { History } from "./History";
import { Portal } from "./Portal";
import { Rescan } from "./Rescan";

function Shell({ batchId, children }: { batchId?: string; children: ReactNode }) {
  return (
    <>
      <DemoBanner />
      <header className="topbar">
        <strong>Inspect Chain · Buyer</strong>
        {batchId && (
          <nav aria-label="Buyer pages">
            <Link to="/buyer">Batch {batchId}</Link>
          </nav>
        )}
      </header>
      <main className="page">{children}</main>
    </>
  );
}

export function LinkProblem() {
  return (
    <section className="card link-problem" role="alert">
      <h1>This link has expired or is not valid</h1>
      <p>Buyer links work for one batch and for a limited time. Ask the supplier to send you a new link, then open it
        from their message.</p>
      <Note>Factory staff sign in on the <Link to="/login">sign-in page</Link>.</Note>
    </section>
  );
}

function Back() {
  return <p><Link to="/buyer">← Back to the batch</Link></p>;
}

function BuyerPages() {
  const portal = useAsync(api.buyerPortal, []);
  const p = portal.data;
  if (!p) {
    if (portal.loading) return <Shell><Note>Loading your batch…</Note></Shell>;
    const notSigned = portal.error instanceof ApiError && portal.error.status === 409;
    return (
      <Shell>
        {notSigned
          ? <section className="card" role="alert"><h1>Not ready yet</h1><p>The supplier has not signed this batch yet. Open the link again later.</p></section>
          : <ErrorNote error={portal.error} />}
      </Shell>
    );
  }
  return (
    <Shell batchId={p.batch_id}>
      <Routes>
        <Route index element={<Portal p={p} reload={portal.reload} />} />
        <Route path="report" element={<ReportView batchId={p.batch_id} as="buyer" backTo="/buyer" backLabel="Back to the batch" />} />
        <Route path="rescan" element={<><Back /><Rescan batchId={p.batch_id} /></>} />
        <Route path="history" element={<><Back /><History batchId={p.batch_id} /></>} />
        <Route path="*" element={<Navigate to="/buyer" replace />} />
      </Routes>
    </Shell>
  );
}

export function BuyerApp() {
  const [token] = useState(() => captureBuyerToken()); // reads #token= once and cleans the address
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    const onExpired = () => setExpired(true);
    window.addEventListener(BUYER_EXPIRED, onExpired);
    return () => window.removeEventListener(BUYER_EXPIRED, onExpired);
  }, []);
  if (!token || expired) return <Shell><LinkProblem /></Shell>;
  return <BuyerPages />;
}
