def test_homepage_renders_jarvis_interface(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Jarvis" in response.text
    assert 'id="chat-panel"' in response.text
