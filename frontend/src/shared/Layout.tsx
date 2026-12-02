// Owner console frame: navigation, who is logged in, and the DEMO MODE banner. Owner: P2.
import { useEffect, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { clearSession, getSession } from "../lib/session";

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

export function OwnerLayout() {
  const navigate = useNavigate();
  const session = getSession();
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
        </nav>
        <span className="who">
          {session?.name} · unit {session?.unit_id}
          <button type="button" className="secondary small" onClick={() => { clearSession(); navigate("/login"); }}>
            Log out
          </button>
        </span>
      </header>
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}
