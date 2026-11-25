def test_login_success_admin(client):
    res = client.post("/api/auth/login", json={
        "email": "priya.s@threadora.in",
        "password": "admin123"
    })
    assert res.status_code == 200
    data = res.json()
    assert "token" in data
    assert data["user"]["role"] == "admin"
    assert data["user"]["email"] == "priya.s@threadora.in"
    # Admin gets all tickets
    assert len(data["state"]["tickets"]) >= 5

def test_login_success_customer(client):
    res = client.post("/api/auth/login", json={
        "email": "rohan.m@example.com",
        "password": "customer123"
    })
    assert res.status_code == 200
    data = res.json()
    assert "token" in data
    assert data["user"]["role"] == "customer"
    assert data["user"]["customerId"] == "CUS-101"
    # Scoped: Rohan only sees his own tickets
    for t in data["state"]["tickets"]:
        assert t["customerEmail"].lower() == "rohan.m@example.com" or t["customerId"] == "CUS-101"

def test_login_failure_wrong_password(client):
    res = client.post("/api/auth/login", json={
        "email": "priya.s@threadora.in",
        "password": "wrongpassword"
    })
    assert res.status_code == 401

def test_role_scoped_state(client, customer_token, admin_token):
    # Customer gets scoped state
    cust_res = client.get("/api/state", headers={"Authorization": f"Bearer {customer_token}"})
    assert cust_res.status_code == 200
    cust_state = cust_res.json()["state"]
    # Rohan cannot see Ava's tickets
    ava_tickets = [t for t in cust_state["tickets"] if t["customerEmail"] == "ava.k@example.com"]
    assert len(ava_tickets) == 0

    # Admin gets full state
    admin_res = client.get("/api/state", headers={"Authorization": f"Bearer {admin_token}"})
    assert admin_res.status_code == 200
    admin_state = admin_res.json()["state"]
    admin_ava = [t for t in admin_state["tickets"] if t["customerEmail"] == "ava.k@example.com"]
    assert len(admin_ava) > 0

def test_admin_route_forbidden_for_customer(client, customer_token):
    res = client.post("/api/reset-demo", headers={"Authorization": f"Bearer {customer_token}"})
    assert res.status_code == 403
