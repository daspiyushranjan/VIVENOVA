import pytest
from fastapi.testclient import TestClient
from app.main import app
from data.seed_data import seed

@pytest.fixture(scope="session", autouse=True)
def setup_database():
    seed()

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
