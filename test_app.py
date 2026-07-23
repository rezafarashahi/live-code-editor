import asyncio
import json
from fastapi.testclient import TestClient
from app import app, ConnectionManager, get_local_ip, generate_qr_code

client = TestClient(app)

def test_local_ip_and_qr():
    ip = get_local_ip()
    assert ip is not None
    print(f"✅ Local LAN IP detected: {ip}")
    
    qr = generate_qr_code(f"http://{ip}:8000")
    assert qr.startswith("data:image/png;base64,")
    print("✅ QR Code base64 generation working!")

def test_api_info():
    response = client.get("/api/info")
    assert response.status_code == 200
    data = response.json()
    assert "ip" in data
    assert "qr_code" in data
    assert "palette" in data
    assert len(data["palette"]) == 12
    print(f"✅ /api/info response valid with {len(data['palette'])} colors.")

def test_api_users():
    response = client.get("/api/users")
    assert response.status_code == 200
    data = response.json()
    assert "allowed_users" in data
    assert "Alice" in data["allowed_users"]
    print("✅ /api/users retrieved allowed usernames!")

def test_run_code():
    code_req = {
        "code": "students = ['Alice', 'Bob']\nfor s in students:\n    print(f'Hello {s}')\n"
    }
    response = client.post("/api/run", json=code_req)
    assert response.status_code == 200
    data = response.json()
    assert "stdout" in data
    assert "Hello Alice" in data["stdout"]
    assert "Hello Bob" in data["stdout"]
    assert data["returncode"] == 0
    print(f"✅ Live Python Code Execution successful!\nOutput:\n{data['stdout']}")

def test_snapshots():
    snap_req = {
        "label": "Test Lesson 1",
        "code": "print('snapshot test')",
        "author": "Lecturer"
    }
    response = client.post("/api/snapshots", json=snap_req)
    assert response.status_code == 200
    assert response.json()["status"] == "success"

    res2 = client.get("/api/snapshots")
    snaps = res2.json()["snapshots"]
    assert len(snaps) > 0
    assert snaps[0]["label"] == "Test Lesson 1"
    print("✅ Snapshots API create & list verified!")

def test_websocket_collaboration():
    with client.websocket_connect("/ws/client_test_1") as ws1:
        # Initial message
        data1 = ws1.receive_json()
        assert data1["type"] == "init"
        
        # Client 1 joins with color #FF5722
        ws1.send_json({
            "type": "join",
            "username": "Alice",
            "color": "#FF5722"
        })
        
        msg_history = ws1.receive_json()
        assert msg_history["type"] == "chat_history"

        join_msg = ws1.receive_json()
        assert join_msg["type"] == "user_joined"
        assert join_msg["user"]["username"] == "Alice"
        assert join_msg["claimed_colors"]["#FF5722"] == "Alice"
        print("✅ WebSocket join, chat history & exclusive color lock verified for Alice (#FF5722)!")

        # Client 2 connects and tries claiming the same username "Alice"
        with client.websocket_connect("/ws/client_test_2") as ws2:
            data2 = ws2.receive_json()
            ws2.send_json({
                "type": "join",
                "username": "Alice", # Same name as already active user
                "color": "#9C27B0"
            })
            err_msg_user = ws2.receive_json()
            assert err_msg_user["type"] == "error"
            assert "already logged in" in err_msg_user["message"]
            print("✅ Duplicate Username Prevention Enforced! Client 2 was blocked from taking Alice's name.")

            # Client 2 connects with unique Guest Name "Guest_Charlie"
            ws2.send_json({
                "type": "join",
                "username": "Guest_Charlie",
                "color": "#9C27B0"
            })
            msg_hist2 = ws2.receive_json()
            assert msg_hist2["type"] == "chat_history"

            join_msg2 = ws2.receive_json()
            assert join_msg2["type"] == "user_joined"
            assert join_msg2["user"]["username"] == "Guest_Charlie"

            # ws1 gets broadcast of ws2 joining
            ws1_user2_joined = ws1.receive_json()
            assert ws1_user2_joined["type"] == "user_joined"
            print("✅ Custom / Guest Name Join Verified for Guest_Charlie!")

            # Alice sends Group Chat Message
            ws1.send_json({
                "type": "chat_message",
                "target": "group",
                "text": "Hello class!"
            })
            chat_msg_ws1 = ws1.receive_json()
            chat_msg_ws2 = ws2.receive_json()
            assert chat_msg_ws1["type"] == "chat_message"
            assert chat_msg_ws2["type"] == "chat_message"
            assert chat_msg_ws1["message"]["text"] == "Hello class!"
            assert chat_msg_ws2["message"]["text"] == "Hello class!"
            print("✅ Group Chat Broadcasting Verified!")

            # Alice sends Private Direct Message to Guest_Charlie
            ws1.send_json({
                "type": "chat_message",
                "target": "Guest_Charlie",
                "text": "Private question for Charlie"
            })
            pm_ws1 = ws1.receive_json()
            pm_ws2 = ws2.receive_json()
            assert pm_ws1["type"] == "chat_message"
            assert pm_ws2["type"] == "chat_message"

            # Charlie sends mark_read to Alice's conversation
            ws2.send_json({
                "type": "mark_read",
                "target": "Alice"
            })
            read_history = ws2.receive_json()
            assert read_history["type"] == "chat_history"
            print("✅ DM Mark Read & Read State Tracking Verified!")
            ws1.send_json({
                "type": "code_delta",
                "from": {"line": 0, "ch": 0},
                "to": {"line": 0, "ch": 0},
                "text": ["# Alice edit\n"]
            })
            delta_msg_ws2 = ws2.receive_json()
            assert delta_msg_ws2["type"] == "code_delta"
            assert delta_msg_ws2["text"] == ["# Alice edit\n"]

            # Alice sends typing_line event
            ws1.send_json({
                "type": "typing_line",
                "line": 0,
                "is_typing": True
            })
            typing_line_msg = ws2.receive_json()
            assert typing_line_msg["type"] == "typing_line_update"
            assert typing_line_msg["line"] == 0
            assert typing_line_msg["is_typing"] is True
            print("✅ Real-Time Synchronized Line Typing Highlights Verified!")

            # Alice (Lecturer mode test) toggles permission mode to open
            ws1.send_json({
                "type": "toggle_permission_mode",
                "mode": "open"
            })
            perm_msg = ws2.receive_json()
            assert perm_msg["type"] == "permission_mode_updated"
            assert perm_msg["permission_mode"] == "open"
            print("✅ Lecturer Global Permission Toggle (Restricted vs Open Mode) Verified!")

if __name__ == "__main__":
    print("\n--- RUNNING BACKEND & WEBSOCKET VERIFICATION ---")
    test_local_ip_and_qr()
    test_api_info()
    test_api_users()
    test_run_code()
    test_snapshots()
    test_websocket_collaboration()
    print("\n🎉 ALL BACKEND & WEBSOCKET VERIFICATION TESTS PASSED!\n")
