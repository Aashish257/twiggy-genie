from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app

PAGE = '<!doctype html><div id="root"></div>'


@pytest.fixture
def website(tmp_path: Path) -> TestClient:
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(PAGE)
    (folder / "leaf.svg").write_text("<svg/>")
    (folder / "assets" / "index-abc.js").write_text("run()")
    (tmp_path / "secret.txt").write_text("secret")
    return TestClient(create_app(Settings(_env_file=None, website_dir=folder)))


@pytest.mark.parametrize("path", ["/", "/login", "/orders", "/profile", "/does/not/exist"])
def test_every_page_gets_the_website_and_is_checked_again(website: TestClient, path: str) -> None:
    response = website.get(path)

    assert (response.status_code, response.text) == (200, PAGE)
    assert response.headers["cache-control"] == "no-cache"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_assets_are_kept_by_the_browser(website: TestClient) -> None:
    response = website.get("/assets/index-abc.js")

    assert response.text == "run()"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert website.get("/leaf.svg").headers["cache-control"] == "no-cache"


def test_a_missing_asset_is_not_the_website(website: TestClient) -> None:
    # An old page would otherwise run HTML as a script, and keep it for a year.
    response = website.get("/assets/index-old.js")

    assert response.status_code == 404
    assert "immutable" not in response.headers.get("cache-control", "")


@pytest.mark.parametrize("path", ["/api", "/api/does-not-exist", "/mcp/", "/mcp/other"])
def test_errors_of_the_api_stay_json(website: TestClient, path: str) -> None:
    response = website.get(path, follow_redirects=False)

    assert "<div" not in response.text
    if response.status_code != 307:  # /mcp/ is redirected to /mcp, as without the website.
        assert (response.status_code, response.json()) == (404, {"detail": "Not Found"})


def test_the_api_works_as_without_the_website(website: TestClient) -> None:
    assert website.get("/api/health").json() == {"status": "ok"}
    refused = website.post("/api/health")
    assert (refused.status_code, refused.headers["allow"]) == (405, "GET")
    assert website.get("/openapi.json").json()["info"]["title"] == "Twiggy Genie API"


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt"])
def test_files_outside_the_website_are_never_served(website: TestClient, path: str) -> None:
    assert "secret" not in website.get(path).text


def test_there_is_no_website_unless_configured(client: TestClient) -> None:
    assert client.get("/").status_code == 404


def test_a_folder_without_a_built_website_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="WEBSITE_DIR"):
        Settings(_env_file=None, website_dir=tmp_path)
