"""End-to-end FastAPI route smoke test across all modules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from vinaa_vangi.config import settings
from vinaa_vangi.main import app


def test_full_api_workflow(tmp_path):
    orig_db = settings.db_path
    settings.db_path = tmp_path / "e2e.db"
    try:
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            html_res = client.get("/")
            assert html_res.status_code == 200
            assert "Vinaa Vangi" in html_res.text

            # Questions seeded
            q_res = client.get("/api/questions?limit=5").json()
            assert q_res["counts"]["all"] >= 400

            # Blueprints & ToS Grid
            bps = client.get("/api/blueprints").json()["items"]
            assert len(bps) >= 2
            bp_id = bps[0]["id"]
            assert client.get(f"/api/blueprints/{bp_id}/grid").status_code == 200

            # Generate Paper via CP-SAT
            gen = client.post("/api/papers/generate", json={"blueprint_id": bp_id, "candidate_count": 1}).json()
            assert gen["feasible"] is True
            paper_id = gen["candidates"][0]["paper"]["id"]

            # Export PDF + verify invisible watermark
            pdf_res = client.get(f"/api/papers/{paper_id}/export?format=pdf")
            assert pdf_res.status_code == 200
            assert pdf_res.content[:4] == b"%PDF"
            wm = client.post("/api/papers/verify-watermark", files={"file": ("paper.pdf", pdf_res.content, "application/pdf")}).json()
            assert wm["found"] is True and wm["verified"] is True

            # Two-person approval
            a1 = client.post(f"/api/papers/{paper_id}/approve", json={"actor_id": "reviewer-1", "actor_name": "Kavitha", "actor_role": "reviewer"})
            assert a1.status_code == 200
            assert a1.json()["paper"]["status"] == "pending_second_approval"
            a2 = client.post(f"/api/papers/{paper_id}/approve", json={"actor_id": "reviewer-2", "actor_name": "Senthil", "actor_role": "reviewer"})
            assert a2.status_code == 200
            assert a2.json()["paper"]["status"] == "approved"

            # Time-lock blocks export when future release_at is set
            future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
            assert client.post(f"/api/papers/{paper_id}/time-lock", json={"release_at": future}).status_code == 200
            assert client.get(f"/api/papers/{paper_id}/export?format=pdf").status_code == 403

            # I/O export
            assert client.get("/api/io/export?format=csv").status_code == 200
            assert client.get("/api/io/export?format=qti30").status_code == 200

            # Item Analysis CSV round-trip
            sample_csv = client.get(f"/api/analysis/sample-csv?paper_id={paper_id}").content
            ia_res = client.post(
                "/api/analysis/run-csv",
                data={"title": "E2E Analysis", "paper_id": paper_id, "actor_role": "exam_cell"},
                files={"file": ("resp.csv", sample_csv, "text/csv")},
            )
            assert ia_res.status_code == 200
            assert ia_res.json()["sample_size"] == 30

            # Security audit log & chain verification
            audit = client.get("/api/security/audit").json()
            assert audit["chain_status"]["valid"] is True
            assert len(audit["logs"]) >= 3

            # Offline Eval Harness
            ev = client.get("/api/eval/run").json()
            assert ev["all_passed"] is True
    finally:
        settings.db_path = orig_db
