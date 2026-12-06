def _login(client, email: str, password: str) -> str:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return res.json()["token"]


def _headers(token: str):
    return {"Authorization": f"Bearer {token}"}


def test_customer_sees_only_own_tickets_in_list_and_state(client, customer_token):
    # Rohan Mehta is CUS-101; only CUS-101 tickets should appear
    res = client.get("/api/tickets", headers=_headers(customer_token))
    assert res.status_code == 200
    tickets = res.json()["tickets"]
    assert len(tickets) >= 1
    assert all(t["customerId"] == "CUS-101" for t in tickets)

    state_res = client.get("/api/state", headers=_headers(customer_token))
    assert state_res.status_code == 200
    assert all(t["customerId"] == "CUS-101" for t in state_res.json()["state"]["tickets"])


def test_customer_cannot_read_other_customers_ticket(client, customer_token):
    # VN-3844 belongs to Ava Kapoor (CUS-102)
    res = client.get("/api/tickets/VN-3844", headers=_headers(customer_token))
    assert res.status_code == 403


def test_customer_cannot_reply_to_other_customers_ticket(client, customer_token):
    res = client.post(
        "/api/tickets/VN-3844/reply",
        headers=_headers(customer_token),
        json={"body": "Trying to reply to another user's ticket"},
    )
    assert res.status_code == 403


def test_customer_sees_only_own_orders_in_state(client, customer_token):
    res = client.get("/api/state", headers=_headers(customer_token))
    assert res.status_code == 200
    orders = res.json()["state"]["orders"]
    assert len(orders) >= 1
    assert all(o["customerId"] == "CUS-101" for o in orders)


def test_customer_cannot_cancel_foreign_order(client, customer_token):
    # #VN-2845 belongs to CUS-102
    res = client.post(
        "/api/orders/VN-2845/cancel",
        headers=_headers(customer_token),
        json={"reason": "Unauthorized cancel attempt"},
    )
    assert res.status_code == 403


def test_agent_role_can_read_any_ticket(client):
    agent_token = _login(client, "ananya.r@threadora.in", "agent123")
    res_1 = client.get("/api/tickets/VN-3842", headers=_headers(agent_token))
    res_2 = client.get("/api/tickets/VN-3844", headers=_headers(agent_token))
    assert res_1.status_code == 200
    assert res_2.status_code == 200


def test_agent_role_cannot_call_direct_refund_endpoint_403(client):
    agent_token = _login(client, "ananya.r@threadora.in", "agent123")
    res = client.post(
        "/api/orders/VN-2845/refund",
        headers=_headers(agent_token),
        json={
            "idempotency_key": "agent-attempt-001",
            "amountInr": 500,
            "reasonCode": "DUPLICATE_CHARGE",
        },
    )
    assert res.status_code == 403


def test_admin_can_access_analytics_while_customer_gets_403(client, admin_token, customer_token):
    admin_res = client.get("/api/analytics?range=today", headers=_headers(admin_token))
    assert admin_res.status_code == 200
    assert "totalTickets" in admin_res.json()

    cust_res = client.get("/api/analytics?range=today", headers=_headers(customer_token))
    assert cust_res.status_code == 403


def test_customer_cannot_submit_csat_for_foreign_ticket(client, customer_token):
    res = client.post(
        "/api/tickets/VN-3844/csat",
        headers=_headers(customer_token),
        json={"score": 1, "comment": "Foreign ticket spam"},
    )
    assert res.status_code == 403
