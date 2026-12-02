// Setup wizard: product, gray card, inspection region, samples + model (P1), signing key. Owner: P2.
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import type { Product, Roi } from "../lib/types";
import { ActionButton, ErrorNote, Note, useAsync } from "../shared/ui";
import { RoiCanvas } from "./RoiCanvas";
import { SamplesStep } from "./Samples";

export function ProductPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const products = useAsync(api.products, []);
  const [name, setName] = useState("");
  return (
    <div className="row wrap">
      <label htmlFor="product">Product</label>
      <select id="product" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose a product…</option>
        {(products.data ?? []).map((p) => (
          <option key={p.product_id} value={p.product_id}>{p.product_id} · {p.name}</option>
        ))}
      </select>
      <input aria-label="New product name" placeholder="New product name" value={name}
             onChange={(e) => setName(e.target.value)} />
      <ActionButton kind="secondary" disabled={!name.trim()} onAction={async () => {
        const p = await api.createProduct(name.trim());
        setName("");
        await products.reload();
        onChange(p.product_id);
      }}>Create product</ActionButton>
      <ErrorNote error={products.error} />
    </div>
  );
}

function RoiStep({ product, onSaved }: { product: Product; onSaved: (p: Product) => void }) {
  const [src, setSrc] = useState<string | null>(null);
  const [roi, setRoi] = useState<Roi | null>(product.roi);
  const [ack, setAck] = useState(false);
  useEffect(() => () => { if (src) URL.revokeObjectURL(src); }, [src]);
  useEffect(() => setRoi(product.roi), [product]);

  return (
    <div>
      {product.roi_locked
        ? <Note>The region is locked (scans exist or you locked it). Changing it would change what every severity percentage means.</Note>
        : <Note>Load a reference photo taken with the inspection rig, then drag a rectangle around the inspection region. The photo is not uploaded.</Note>}
      <input type="file" accept="image/*" aria-label="Reference photo" disabled={product.roi_locked}
             onChange={(e) => { const f = e.target.files?.[0]; if (f) setSrc(URL.createObjectURL(f)); }} />
      {src && <RoiCanvas src={src} value={roi} onChange={setRoi} disabled={product.roi_locked} />}
      <p className="mono" data-testid="roi-values">
        {roi ? `x ${roi.x}, y ${roi.y}, ${roi.w} × ${roi.h} px of a ${roi.ref_width} × ${roi.ref_height} photo` : "No region drawn yet."}
      </p>
      <div className="row wrap">
        <ActionButton disabled={!roi || product.roi_locked} onAction={async () => onSaved(await api.setRoi(product.product_id, roi!))}>
          Save region
        </ActionButton>
        <label className="inline">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} disabled={product.roi_locked} />
          I understand a locked region cannot be changed
        </label>
        <ActionButton kind="danger" disabled={!product.roi || !ack || product.roi_locked}
                      onAction={async () => onSaved(await api.lockRoi(product.product_id))}>
          Lock region
        </ActionButton>
      </div>
    </div>
  );
}

function KeyStep() {
  const key = useAsync(api.signingKey, []);
  const [password, setPassword] = useState("");
  const missing = key.error instanceof ApiError && key.error.status === 404;
  if (key.data) {
    return <p>Signing key ready. Fingerprint <strong className="mono">{key.data.fingerprint_display}</strong>: buyers see this on every report.</p>;
  }
  if (!missing) return <ErrorNote error={key.error} />;
  return (
    <div className="row wrap">
      <Note>Create the unit's signing key once. It is stored encrypted with your password; only you can sign with it.</Note>
      <input type="password" aria-label="Your password" placeholder="Your password" value={password}
             onChange={(e) => setPassword(e.target.value)} />
      <ActionButton disabled={!password} onAction={async () => { await api.createSigningKey(password); setPassword(""); await key.reload(); }}>
        Create signing key
      </ActionButton>
    </div>
  );
}

export function Setup() {
  const [params, setParams] = useSearchParams();
  const productId = params.get("product") ?? "";
  const product = useAsync(() => (productId ? api.product(productId) : Promise.resolve(null)), [productId]);

  return (
    <>
      <h1>Setup</h1>
      <section className="card">
        <h2>1. Product</h2>
        <ProductPicker value={productId} onChange={(id) => setParams(id ? { product: id } : {})} />
      </section>
      <section className="card">
        <h2>2. Gray card</h2>
        <Note>Keep the neutral gray card in the same corner of every photo. It lets the app correct the light; scans without it are retaken, not scored.</Note>
      </section>
      {product.data && (
        <>
          <section className="card">
            <h2>3. Inspection region</h2>
            <RoiStep product={product.data} onSaved={(p) => product.setData(p)} />
          </section>
          <section className="card">
            <h2>4. Good samples, health check and model</h2>
            <SamplesStep productId={product.data.product_id} roiSet={!!product.data.roi} />
          </section>
        </>
      )}
      <section className="card">
        <h2>5. Signing key</h2>
        <KeyStep />
      </section>
      <ErrorNote error={product.error} />
    </>
  );
}
