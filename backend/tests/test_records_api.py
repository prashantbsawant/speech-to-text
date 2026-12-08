def test_enquiry_with_notes_and_interactions(client):
    e = client.post("/api/enquiries", json={"customer_name": "Layla Haddad", "subject": "Pricing",
                                            "description": "مرحبا، أريد عرض سعر"}).json()
    assert e["id"] and e["description"] == "مرحبا، أريد عرض سعر"
    upd = client.put(f"/api/enquiries/{e['id']}", json={**e, "description": "Updated by dictation."}).json()
    assert upd["description"] == "Updated by dictation."
    n = client.post(f"/api/enquiries/{e['id']}/notes", json={"body": "Call back Tuesday at 3pm."})
    assert n.status_code == 201
    i = client.post(f"/api/enquiries/{e['id']}/interactions", json={"channel": "call", "summary": "Discussed $4,500."})
    assert i.status_code == 201
    assert len(client.get(f"/api/enquiries/{e['id']}/notes").json()) == 1
    assert client.get("/api/search", params={"q": "Layla"}).json()["enquiries"][0]["id"] == e["id"]
    assert client.get("/api/enquiries", params={"q": "Pricing"}).json()[0]["id"] == e["id"]
    assert client.delete(f"/api/enquiries/{e['id']}").status_code == 204
    assert client.get(f"/api/enquiries/{e['id']}/notes").status_code == 404


def test_tasks_meetings_messages_chat(client):
    t = client.post("/api/tasks", json={"title": "Send proposal", "description": "Include Q3 numbers"}).json()
    assert client.post(f"/api/tasks/{t['id']}/comments", json={"body": "Done draft"}).status_code == 201
    m = client.post("/api/meetings", json={"title": "Weekly sync", "notes": "um so we agreed"}).json()
    assert m["notes"] == "um so we agreed"
    assert client.post("/api/messages", json={"to_address": "not-an-email"}).status_code == 422
    assert client.post("/api/messages", json={"to_address": "a@b.co", "body": "Hi"}).status_code == 201
    r = client.post("/api/chat", json={"content": "Hello"}).json()
    assert r["assistant_configured"] is False and r["user"]["content"] == "Hello"
