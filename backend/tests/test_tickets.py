def test_create_and_get_ticket(client, customer_token):
    res = client.post("/api/tickets", headers={"Authorization": f"Bearer {customer_token}"}, json={
        "subject": "Need help with linen shirt sizing",
        "message": "Is size M true to size?",
        "topic": "Sizing & Fit"
    })
    assert res.status_code == 200
    data = res.json()
    assert "ticket" in data
    ticket = data["ticket"]
    assert ticket["status"] == "Open"
    assert ticket["priority"] == "P3"
    assert len(ticket["messages"]) == 1
    assert ticket["messages"][0]["body"] == "Is size M true to size?"

    # Verify single ticket lookup
    t_id = ticket["id"]
    get_res = client.get(f"/api/tickets/{t_id}", headers={"Authorization": f"Bearer {customer_token}"})
    assert get_res.status_code == 200
    assert get_res.json()["ticket"]["id"] == t_id

def test_reply_to_ticket(client, customer_token):
    # Create ticket first
    create_res = client.post("/api/tickets", headers={"Authorization": f"Bearer {customer_token}"}, json={
        "subject": "Delivery question",
        "message": "When will it arrive?"
    })
    ticket_id = create_res.json()["ticket"]["id"]

    # Customer replies
    reply_res = client.post(f"/api/tickets/{ticket_id}/reply", headers={"Authorization": f"Bearer {customer_token}"}, json={
        "body": "Also adding that my address has gate code 402."
    })
    assert reply_res.status_code == 200
    ticket = reply_res.json()["ticket"]
    assert len(ticket["messages"]) == 2
    assert ticket["messages"][1]["body"] == "Also adding that my address has gate code 402."

def test_request_human(client, customer_token):
    create_res = client.post("/api/tickets", headers={"Authorization": f"Bearer {customer_token}"}, json={
        "subject": "Unhappy with AI answers",
        "message": "I need human assistance."
    })
    ticket_id = create_res.json()["ticket"]["id"]

    esc_res = client.post(f"/api/tickets/{ticket_id}/request-human", headers={"Authorization": f"Bearer {customer_token}"}, json={
        "reason": "Customer needs immediate manual manager review."
    })
    assert esc_res.status_code == 200
    ticket = esc_res.json()["ticket"]
    assert ticket["humanRequested"] is True
    assert ticket["aiPausedForHuman"] is True
    assert ticket["status"] == "Human Requested"
    assert ticket["priority"] == "P1"
    assert ticket["priorityLabel"] == "Urgent"

def test_reset_demo(client, admin_token):
    res = client.post("/api/reset-demo", headers={"Authorization": f"Bearer {admin_token}"})
    assert res.status_code == 200
    data = res.json()
    assert "state" in data
    assert len(data["state"]["tickets"]) >= 5
