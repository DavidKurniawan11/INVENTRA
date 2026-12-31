from datetime import date

from fastapi.testclient import TestClient


def ask(client, question, conversation_id=None):
    payload = {"question": question}
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    return client.post("/api/assistant/ask", json=payload)


def test_assistant_answers_are_based_on_inventory_and_agent_rules(client):
    created = client.post(
        "/api/barang",
        json={
            "nama_barang": "Minyak",
            "jumlah_stok": 4,
            "batas_minimum": 5,
            "satuan": "liter",
        },
    )
    item_id = created.json()["id_barang"]
    client.post(
        f"/api/stok/{item_id}/transaksi",
        json={"jenis": "penjualan", "jumlah": 2},
    )

    total = ask(client, "Berapa total barang sekarang?").json()
    assert "1" in total["answer"]
    assert total["provider"] == "rule-based"
    assert total["generative_ai_enabled"] is False

    recommendation = ask(client, "Barang apa yang perlu direstok?")
    assert recommendation.status_code == 200
    assert "Minyak" in recommendation.json()["answer"]
    assert "8 liter" in recommendation.json()["answer"]

    sales = ask(client, "Berapa unit barang terjual hari ini?")
    assert "2 unit terjual" in sales.json()["answer"]
    assert client.get("/api/stok").json()[0]["jumlah_stok"] == 2

    period = ask(
        client,
        f"Ringkasan riwayat transaksi {date.today().isoformat()} sampai {date.today().isoformat()}",
    )
    assert "penjualan 1 transaksi / 2 unit" in period.json()["answer"]


def test_assistant_empty_state_sanitization_and_conversation_delete(client):
    response = ask(client, "password=not-a-secret Berapa total barang?")
    assert response.status_code == 200
    conversation_id = response.json()["conversation_id"]
    assert "0" in response.json()["answer"]
    history = client.get(f"/api/assistant/conversations/{conversation_id}").json()
    assert "not-a-secret" not in str(history)
    assert "[redacted]" in str(history)

    empty_inventory = ask(client, "Bagaimana kondisi stok?")
    assert "Data persediaan belum tersedia" in empty_inventory.json()["answer"]

    deleted = client.delete(f"/api/assistant/conversations/{conversation_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/assistant/conversations/{conversation_id}").status_code == 404


def test_assistant_conversations_are_isolated_by_user(client):
    response = ask(client, "Berapa total barang?")
    conversation_id = response.json()["conversation_id"]
    created = client.post(
        "/api/users",
        json={
            "username": "assistant-operator",
            "display_name": "Assistant Operator",
            "role": "OPERATOR",
            "password": "assistant-initial-2026",
        },
    )
    assert created.status_code == 201

    with TestClient(client.app) as operator:
        login = operator.post(
            "/api/auth/login",
            json={"username": "assistant-operator", "password": "assistant-initial-2026"},
        )
        operator.headers.update({"X-CSRF-Token": login.json()["csrf_token"]})
        changed = operator.post(
            "/api/auth/change-password",
            json={
                "current_password": "assistant-initial-2026",
                "new_password": "assistant-new-password-2026",
            },
        )
        assert changed.status_code == 200
        assert operator.get("/api/assistant/conversations").json() == []
        assert operator.get(f"/api/assistant/conversations/{conversation_id}").status_code == 404
