import pytest
from fastapi.testclient import TestClient
from app.config import settings
from app.main import app
from app.services.rate_limit import rate_limiter
from data.seed_data import seed

@pytest.fixture(scope="session", autouse=True)
def setup_database():
    settings.DRY_RUN = False
    seed()

@pytest.fixture(autouse=True)
def reset_dry_run_and_rate_limits():
    prev_dry_run = settings.DRY_RUN
    settings.DRY_RUN = False
    rate_limiter.reset()
    yield
    settings.DRY_RUN = prev_dry_run
    rate_limiter.reset()

@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture
def admin_token(client):
    res = client.post("/api/auth/login", json={
        "email": "priya.s@threadora.in",
        "password": "admin123"
    })
    assert res.status_code == 200
    return res.json()["token"]

@pytest.fixture
def customer_token(client):
    res = client.post("/api/auth/login", json={
        "email": "rohan.m@example.com",
        "password": "customer123"
    })
    assert res.status_code == 200
    return res.json()["token"]
