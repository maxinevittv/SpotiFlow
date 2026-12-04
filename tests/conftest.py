import functools
import inspect

import pytest

from app import db


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    """Przekierowuje WSZYSTKIE funkcje app.db (z parametrem db_path) do tymczasowej bazy.

    Domyślne argumenty `db_path=DB_PATH` są wiązane w chwili definicji funkcji, więc samo
    monkeypatch.setattr(db, "DB_PATH", ...) nie wystarcza — bez tego testy trafiają w prawdziwy
    data/cache.db (lokalnie działa, w CI pliku nie ma i brakuje tabel)."""
    path = tmp_path / "test.db"
    for name, fn in list(vars(db).items()):
        if not inspect.isfunction(fn) or fn.__module__ != db.__name__:
            continue
        sig = inspect.signature(fn)
        if "db_path" not in sig.parameters:
            continue

        def make(f, s):
            @functools.wraps(f)
            def wrapper(*args, **kwargs):
                if "db_path" not in s.bind_partial(*args, **kwargs).arguments:
                    kwargs["db_path"] = path
                return f(*args, **kwargs)

            return wrapper

        monkeypatch.setattr(db, name, make(fn, sig))
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    return path
