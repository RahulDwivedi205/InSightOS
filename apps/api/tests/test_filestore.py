"""STORAGE_BACKEND=database: files live in Postgres, so a host with an empty disk (a worker on
another machine) still finds uploads and model artifacts."""

import shutil
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.ml.artifacts import _path, load_model, save_model
from app.models import StoredFile
from app.services import filestore
from app.services.ingestion.storage import get_import_dir
from tests.conftest import make_token

FIXTURE_DIR = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "mini_store"
HEADERS = {"Authorization": f"Bearer {make_token('user-files', 'files@example.com')}"}
KINDS = ("orders", "order_items", "products", "refunds")


@pytest.fixture()
def database_storage(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "database")
    get_settings.cache_clear()
    assert filestore.enabled()
    yield
    monkeypatch.delenv("STORAGE_BACKEND")
    get_settings.cache_clear()


def _store(api) -> tuple[str, str]:
    ws = api.post("/api/v1/workspaces", json={"name": "Files WS"}, headers=HEADERS).json()["id"]
    store = api.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "Files", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=HEADERS,
    ).json()["id"]
    return ws, store


def test_upload_survives_an_empty_worker_disk(api, admin_sessions, database_storage):
    ws, store = _store(api)
    imp = api.post(
        f"/api/v1/stores/{store}/imports",
        json={"mode": "upsert", "files": [{"kind": k, "filename": f"{k}.csv"} for k in KINDS]},
        headers=HEADERS,
    ).json()["id"]
    for kind in KINDS:
        res = api.post(
            f"/api/v1/imports/{imp}/files/{kind}",
            files={"file": (f"{kind}.csv", (FIXTURE_DIR / f"{kind}.csv").read_bytes(), "text/csv")},
            headers=HEADERS,
        )
        assert res.status_code == 200, res.text

    prefix = f"imports/{ws}/{store}/{imp}/"
    with admin_sessions() as db:
        keys = set(db.execute(select(StoredFile.key)).scalars())
    assert keys == {f"{prefix}{k}.csv" for k in KINDS}

    # The worker runs on another machine: nothing on its disk.
    shutil.rmtree(get_import_dir(uuid.UUID(ws), uuid.UUID(store), uuid.UUID(imp), create=False))
    val = api.post(f"/api/v1/imports/{imp}/validate", headers=HEADERS).json()
    assert val["import"]["status"] == "awaiting_confirmation", val

    shutil.rmtree(get_import_dir(uuid.UUID(ws), uuid.UUID(store), uuid.UUID(imp), create=False))
    conf = api.post(f"/api/v1/imports/{imp}/confirm", headers=HEADERS).json()
    assert conf["import"]["status"] == "succeeded", conf

    # Deleting the import removes its stored files too.
    assert api.delete(f"/api/v1/imports/{imp}", headers=HEADERS).status_code == 200
    with admin_sessions() as db:
        assert db.execute(select(StoredFile.key)).first() is None


def test_model_artifact_loads_on_a_host_without_it(api, admin_sessions, database_storage):
    xgb = pytest.importorskip("xgboost")
    import numpy as np

    ws, store = _store(api)
    booster = xgb.train({"verbosity": 0}, xgb.DMatrix(np.arange(20.0).reshape(10, 2), label=np.arange(10.0)), 2)
    key = f"models/{ws}/{store}/{uuid.uuid4()}.ubj"
    with admin_sessions() as db:
        sha = save_model(booster, key, db=db, workspace_id=uuid.UUID(ws))
        db.commit()
    _path(key).unlink()  # another host: not on disk
    with admin_sessions() as db:
        loaded = load_model(key, sha, db=db)
    assert _path(key).is_file()
    assert loaded.num_boosted_rounds() == 2


def test_local_backend_stores_nothing_in_the_database(api, admin_sessions):
    assert not filestore.enabled()
    _, store = _store(api)
    assert api.post(f"/api/v1/stores/{store}/demo-import", headers=HEADERS).status_code in (200, 201)
    with admin_sessions() as db:
        assert db.execute(select(StoredFile.key)).first() is None
