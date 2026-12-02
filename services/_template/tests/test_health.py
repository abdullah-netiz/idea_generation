from fastapi.testclient import TestClient

from src.main import app


def test_health_ready_metrics():
    c = TestClient(app)
    assert c.get("/health").status_code == 200
    assert c.get("/ready").status_code == 200
    assert c.get("/metrics").status_code == 200
    assert c.get("/info").json() == {"service": "template"}
