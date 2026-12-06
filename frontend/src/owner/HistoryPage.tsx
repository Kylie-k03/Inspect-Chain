// Owner's quality history: pick a product, see its p-chart and rows (buyer/History.tsx). Owner: P3.
import { useNavigate, useParams } from "react-router-dom";
import { History } from "../buyer/History";
import { ProductPicker } from "./Setup";

export function HistoryPage() {
  const { productId = "" } = useParams();
  const navigate = useNavigate();
  return (
    <>
      <h1>Quality history</h1>
      <section className="card">
        <ProductPicker value={productId} onChange={(id) => navigate(id ? `/owner/history/${encodeURIComponent(id)}` : "/owner/history")} />
      </section>
      {productId && <History productId={productId} />}
    </>
  );
}
