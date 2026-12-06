// Owner console frame: navigation, who is logged in, the factory, and the DEMO MODE banner. Owner: P2.
import { useEffect, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { clearSession, getSession } from "../lib/session";
import type { FactoryInfo } from "../lib/types";

export function DemoBanner() {
  const [demo, setDemo] = useState(false);
  useEffect(() => {
    api.health().then((h) => setDemo(h.demo_mode)).catch(() => setDemo(false));
  }, []);
  if (!demo) return null;
  return (
    <div className="demo-banner" role="status">
      DEMO MODE: agent replies are replayed from recordings and some data is seeded. Not real inspections.
    </div>
  );
}

/** Sign out: the server stops accepting this token, then the local session is cleared. */
export function useSignOut() {
  const navigate = useNavigate();
  return async () => {
    try {
      await api.logout();
    } catch {
      /* already expired or offline: clearing the local session is enough */
    }
    clearSession();
    navigate("/login", { replace: true });
  };
}

/** The signed-in factory, from GET /auth/me (the server's view, never a value kept in the browser). */
export function useFactory(): FactoryInfo | null {
  const [factory, setFactory] = useState<FactoryInfo | null>(null);
  useEffect(() => {
    let live = true;
    api.me().then((m) => { if (live) setFactory(m.factory ?? null); }).catch(() => undefined);
    return () => { live = false; };
  }, []);
  return factory;
}

export function FactoryStrip({ factory }: { factory: FactoryInfo | null }) {
  if (!factory) return null;
  const parts: [string, string | null][] = [
    ["Factory ID", factory.factory_id], ["Owner", factory.owner_name], ["Email", factory.email], ["Mobile", factory.mobile],
  ];
  return (
    <div className="factory-strip" aria-label="Your factory">
      <strong>{factory.factory_name}</strong>
      {parts.filter(([, v]) => v).map(([k, v]) => (
        <span key={k}><span className="factory-key">{k}</span> <span className={k === "Factory ID" ? "mono" : undefined}>{v}</span></span>
      ))}
    </div>
  );
}

export function OwnerLayout() {
  const session = getSession();
  const signOut = useSignOut();
  const factory = useFactory();
  return (
    <>
      <DemoBanner />
      <header className="topbar">
        <strong>Inspect Chain · Owner</strong>
        <nav aria-label="Owner console">
          <NavLink to="/owner/setup">Setup</NavLink>
          <NavLink to="/owner/rules">Rules</NavLink>
          <NavLink to="/owner/batches">Batches</NavLink>
          <NavLink to="/owner/approvals">Approvals</NavLink>
          <NavLink to="/owner/history">History</NavLink>
          <NavLink to="/owner/lookup">Lookup</NavLink>
        </nav>
        <span className="who">
          {session?.name} · unit {session?.unit_id}
          <button type="button" className="secondary small" onClick={() => void signOut()}>
            Log out
          </button>
        </span>
      </header>
      <FactoryStrip factory={factory} />
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}
