from app.db.database import normalize_database_url


def test_postgres_url_is_normalized_for_psycopg() -> None:
    assert normalize_database_url("postgresql://postgres:secret@host:5432/postgres") == (
        "postgresql+psycopg://postgres:secret@host:5432/postgres"
    )
    assert normalize_database_url("postgres://postgres:secret@host:5432/postgres").startswith(
        "postgresql+psycopg://"
    )
