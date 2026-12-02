// Draw the inspection region on a reference photo. Owner: P2.
// The photo stays in the browser (object URL); only the rectangle, in the photo's own pixel
// coordinates, is sent to the server. Severity is always a percentage of this region.
import { useRef, useState, type PointerEvent } from "react";
import type { Roi } from "../lib/types";

interface Props {
  src: string;
  value: Roi | null;
  onChange: (roi: Roi) => void;
  disabled?: boolean;
}

type Drag = { x0: number; y0: number; x1: number; y1: number };
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

export function RoiCanvas({ src, value, onChange, disabled }: Props) {
  const img = useRef<HTMLImageElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);

  function toImage(e: PointerEvent): { x: number; y: number } {
    const el = img.current!;
    const r = el.getBoundingClientRect();
    return {
      x: clamp(Math.round(((e.clientX - r.left) * el.naturalWidth) / r.width), 0, el.naturalWidth),
      y: clamp(Math.round(((e.clientY - r.top) * el.naturalHeight) / r.height), 0, el.naturalHeight),
    };
  }

  function finish() {
    if (!drag || !img.current) return;
    const x = Math.min(drag.x0, drag.x1);
    const y = Math.min(drag.y0, drag.y1);
    const w = Math.abs(drag.x1 - drag.x0);
    const h = Math.abs(drag.y1 - drag.y0);
    setDrag(null);
    if (w >= 4 && h >= 4) {
      onChange({ x, y, w, h, ref_width: img.current.naturalWidth, ref_height: img.current.naturalHeight });
    }
  }

  const shown = drag
    ? { x: Math.min(drag.x0, drag.x1), y: Math.min(drag.y0, drag.y1), w: Math.abs(drag.x1 - drag.x0), h: Math.abs(drag.y1 - drag.y0) }
    : value && size && value.ref_width === size.w && value.ref_height === size.h ? value : null;

  return (
    <div
      className={`roi-canvas${disabled ? " disabled" : ""}`}
      data-testid="roi-canvas"
      onPointerDown={(e) => {
        if (disabled || !img.current) return;
        (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
        const p = toImage(e);
        setDrag({ x0: p.x, y0: p.y, x1: p.x, y1: p.y });
      }}
      onPointerMove={(e) => {
        if (!drag) return;
        const p = toImage(e);
        setDrag({ ...drag, x1: p.x, y1: p.y });
      }}
      onPointerUp={finish}
    >
      <img ref={img} src={src} alt="Reference photo of the product" draggable={false}
           onLoad={(e) => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
      {shown && size && (
        <div className="roi-rect" aria-hidden="true" style={{
          left: `${(shown.x / size.w) * 100}%`, top: `${(shown.y / size.h) * 100}%`,
          width: `${(shown.w / size.w) * 100}%`, height: `${(shown.h / size.h) * 100}%`,
        }} />
      )}
    </div>
  );
}
