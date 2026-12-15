from fastapi import FastAPI
import pytest

from app import qa_release
from app.core.errores import ServicioNoDisponible
from scripts.comprobar_version_qa import comprobar


def test_version_no_se_publica_en_produccion():
    app = FastAPI()
    qa_release.registrar(app, "production")
    assert all(r.path != "/qa/version" for r in app.routes)
    qa_release.registrar(app, "qa")
    assert any(r.path == "/qa/version" for r in app.routes)


def test_version_no_expone_variables_privadas(monkeypatch, tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "frontend_commit.txt").write_text("b" * 40)
    monkeypatch.setattr(qa_release, "__file__", str(tmp_path / "app" / "qa_release.py"))
    monkeypatch.setenv("RENDER_GIT_COMMIT", "a" * 40)
    monkeypatch.setenv("SECRET_KEY", "no-debe-aparecer")
    assert qa_release.version_qa() == {"entorno": "qa", "backend_commit": "a" * 40, "frontend_commit": "b" * 40}
    monkeypatch.delenv("RENDER_GIT_COMMIT")
    with pytest.raises(ServicioNoDisponible):
        qa_release.version_qa()


@pytest.mark.parametrize("datos,tipo,sha", [
    ({"entorno": "production", "backend_commit": "a" * 40}, "backend", "a" * 40),
    ({"entorno": "qa", "backend_commit": "b" * 40}, "backend", "a" * 40),
    ({"entorno": "qa", "backend_commit": "a" * 40}, "frontend", "a" * 40),
    ({"entorno": "qa", "backend_commit": "master"}, "backend", "master"),
])
def test_no_se_aprueba_otra_version(datos, tipo, sha):
    with pytest.raises(ValueError):
        comprobar(datos, tipo, sha)


def test_admite_version_exacta():
    comprobar({"entorno": "qa", "frontend_commit": "b" * 40}, "frontend", "b" * 40)
