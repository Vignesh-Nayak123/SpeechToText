def create(client, text="hello world", **extra):
    res = client.post("/api/transcriptions", json={"text": text, **extra})
    assert res.status_code == 201, res.text
    return res.json()


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["database"] == "ok"


def test_create_and_get(client):
    row = create(client, "नमस्ते, how are you?", language="hi", duration_seconds=3.5)
    assert row["id"] > 0
    assert row["language"] == "hi"
    assert row["created_at"] and row["updated_at"]

    res = client.get(f"/api/transcriptions/{row['id']}")
    assert res.status_code == 200
    assert res.json()["text"] == "नमस्ते, how are you?"


def test_create_validation(client):
    assert client.post("/api/transcriptions", json={"text": "   "}).status_code == 422
    assert client.post("/api/transcriptions", json={}).status_code == 422
    assert client.post("/api/transcriptions", json={"text": "x", "duration_seconds": -1}).status_code == 422


def test_list_pagination_newest_first_and_search(client):
    for i in range(15):
        create(client, f"note number {i}" + (" meeting" if i % 5 == 0 else ""))

    page1 = client.get("/api/transcriptions", params={"page": 1, "page_size": 10}).json()
    assert page1["total"] == 15 and len(page1["items"]) == 10
    assert page1["items"][0]["text"].startswith("note number 14")  # newest first

    page2 = client.get("/api/transcriptions", params={"page": 2, "page_size": 10}).json()
    assert len(page2["items"]) == 5

    found = client.get("/api/transcriptions", params={"q": "MEETING"}).json()
    assert found["total"] == 3

    assert client.get("/api/transcriptions", params={"page_size": 1000}).status_code == 422


def test_update(client):
    row = create(client)
    res = client.put(f"/api/transcriptions/{row['id']}", json={"text": "edited text"})
    assert res.status_code == 200
    body = res.json()
    assert body["text"] == "edited text"
    assert body["updated_at"] >= row["updated_at"]

    assert client.put(f"/api/transcriptions/{row['id']}", json={"text": ""}).status_code == 422
    assert client.put("/api/transcriptions/9999", json={"text": "x"}).status_code == 404


def test_delete_and_bulk_delete(client):
    a, b, c = (create(client, t) for t in ("a", "b", "c"))
    assert client.delete(f"/api/transcriptions/{a['id']}").status_code == 204
    assert client.get(f"/api/transcriptions/{a['id']}").status_code == 404
    assert client.delete(f"/api/transcriptions/{a['id']}").status_code == 404

    res = client.post("/api/transcriptions/bulk-delete", json={"ids": [b["id"], c["id"], 12345]})
    assert res.json() == {"deleted": 2}
    assert client.get("/api/transcriptions").json()["total"] == 0
