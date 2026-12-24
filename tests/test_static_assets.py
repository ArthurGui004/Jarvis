def test_stylesheet_is_served_by_the_http_interface(client):
    response = client.get("/static/css/styles.css")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert "#0b1120" in response.text
