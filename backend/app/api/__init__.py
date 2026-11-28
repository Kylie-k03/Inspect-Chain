"""HTTP routers. Every module here that defines `router` (an APIRouter) is mounted by main.py
automatically, so nobody has to edit main.py to add a route file.

Owners: P1 scans, samples, labels, calibration. P2 auth, products, rules, batches, signoff,
health. P3 report, review, alerts, rescan, history, buyer, disputes.

Routers only call services; they never query the database directly.
"""
