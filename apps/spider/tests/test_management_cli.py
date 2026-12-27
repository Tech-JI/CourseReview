import json
from types import SimpleNamespace

import pytest

import run


def test_docker_management_uses_service_database_and_hides_credentials(monkeypatch):
    service = {
        "Config": {
            "Env": [
                "DATABASE__URL=postgres://admin:secret@db/coursereview",
                "SECRET_KEY=private",
            ],
            "Image": "backend:current",
        },
        "NetworkSettings": {"Networks": {"production": {}}},
        "Mounts": [
            {
                "Source": "/etc/coursereview/config.yaml",
                "Destination": "/app/config.yaml",
            }
        ],
    }
    monkeypatch.setattr(run, "_require", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(
        run.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout=json.dumps([service])),
    )
    captured = {}
    monkeypatch.setattr(
        run, "_run", lambda argv, env: captured.update(argv=argv, env=env)
    )
    run._docker_run_manage("backend", ["check"], None)
    assert captured["env"]["DATABASE__URL"] == "postgres://admin:secret@db/coursereview"
    assert "private" not in " ".join(captured["argv"])
    assert "secret@" not in " ".join(captured["argv"])
    assert captured["argv"][-3:] == ["backend:current", "django_manage.py", "check"]
    assert "production" in captured["argv"]


def test_docker_management_rejects_ambiguous_networks(monkeypatch):
    service = {"NetworkSettings": {"Networks": {"one": {}, "two": {}}}}
    monkeypatch.setattr(run, "_require", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(
        run.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout=json.dumps([service])),
    )
    with pytest.raises(run.AppError, match="exactly one network"):
        run._docker_run_manage("backend", ["check"], None)
