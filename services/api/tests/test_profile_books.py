"""P0.4: the profile is the first source of "the user's books" for P0.1's placement join.

Order: the ``books`` parameter, then the profile's books held (flag on and at least one
set), then the books of the user's recorded bets, then none. With the ``profile_settings``
flag off the join answers exactly as it did before this item.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from oddvex_api.archive.placement import resolve_books
from oddvex_api.flags import service as flags

from .conftest import auth_headers
from .profile_support import enable_profile
from .test_api_bets import create, straight

Headers = dict[str, str]


def test_profile_books_are_the_users_books_for_the_placement_join(
    app: FastAPI, client: TestClient
) -> None:
    headers = auth_headers(client)
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    provider = app.state.provider
    bet = create(client, headers, straight(sportsbook="Cardinal Sports"))

    def resolved(books: str | None = None) -> tuple[list[str], str]:
        with app.state.session_factory() as db:
            return resolve_books(db, provider, user_id, books)

    # Flag off: what P0.1 answered before this item.
    assert resolved() == (["cardinal"], "bets")
    # Flag on, nothing set in the profile: still P0.1's answer.
    enable_profile(app)
    assert resolved() == (["cardinal"], "bets")
    # Books set in the profile win over the books of recorded bets.
    client.patch("/v1/me/profile", json={"books_held": ["summit", "northline"]}, headers=headers)
    assert resolved() == (["northline", "summit"], "profile")
    # The parameter still wins over both.
    assert resolved("kestrel") == (["kestrel"], "query")
    # The route says the same.
    with app.state.session_factory() as db:
        flags.set_flag(db, "snapshot_archive", True)
        db.commit()
    prices = client.get(f"/v1/bets/{bet['id']}/placement-prices", headers=headers)
    assert prices.status_code == 200, prices.text
    assert prices.json()["books"] == ["northline", "summit"]
    assert prices.json()["books_source"] == "profile"
    # Flag off again: the stored books no longer steer the join.
    enable_profile(app, False)
    assert resolved() == (["cardinal"], "bets")
    prices = client.get(f"/v1/bets/{bet['id']}/placement-prices", headers=headers)
    assert prices.json()["books_source"] == "bets" and prices.json()["books"] == ["cardinal"]
    # Emptying the list in the profile hands the join back to the bets.
    enable_profile(app)
    client.patch("/v1/me/profile", json={"books_held": []}, headers=headers)
    assert resolved() == (["cardinal"], "bets")


def test_a_user_with_no_bets_and_no_profile_books_has_no_books(
    app: FastAPI, client: TestClient
) -> None:
    headers = auth_headers(client)
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    enable_profile(app)
    with app.state.session_factory() as db:
        assert resolve_books(db, app.state.provider, user_id, None) == ([], "none")
