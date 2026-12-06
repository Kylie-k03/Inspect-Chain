// The audit report inside the app (owner and buyer). Owner: P3 (report), C-061.
// The HTML version is shown in a sandboxed frame (no scripts, no access to this page); the PDF
// is a download. Both come from the same signed manifest and records.
import { Link } from "react-router-dom";
import { api, ApiError, type Caller } from "../lib/api";
import { ActionButton, ErrorNote, Note, useAsync } from "./ui";

export function ReportView({ batchId, as = "staff", backTo, backLabel }: {
  batchId: string;
  as?: Caller;
  backTo: string;
  backLabel: string;
}) {
  const html = useAsync(() => api.reportHtml(batchId, as), [batchId, as]);
  const notSigned = html.error instanceof ApiError && html.error.status === 409;
  return (
    <>
      <div className="row wrap between report-bar">
        <h1>Inspection report · batch {batchId}</h1>
        <div className="row wrap actions">
          <ActionButton busyText="Preparing…" onAction={() => api.downloadReport(batchId, as)}>Download PDF</ActionButton>
          <Link className="button secondary" to={backTo}>{backLabel}</Link>
        </div>
      </div>
      {html.loading && !html.data && <Note>Loading the report…</Note>}
      {notSigned
        ? <p className="error" role="alert">This batch is not signed yet, so it has no report.</p>
        : <ErrorNote error={html.error} />}
      {html.data && (
        <iframe className="report-frame" title={`Inspection report for batch ${batchId}`} sandbox="" srcDoc={html.data} />
      )}
    </>
  );
}
