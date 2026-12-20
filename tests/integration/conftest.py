import os

import psycopg
import pytest
from sqlalchemy.engine import make_url


@pytest.fixture(scope="session", autouse=True)
def exigir_instalacion_aislada():
    uri = os.environ.get("VERIFY_DATABASE_URL")
    if not uri:
        pytest.skip("Requiere el PostgreSQL desechable de integración")
    url = make_url(uri)
    if url.host not in {"127.0.0.1", "::1"} or url.database != "yakukhipu_final" or url.query:
        pytest.fail("La integración requiere el instalador en una base desechable local")
    with psycopg.connect(uri.replace("postgresql+psycopg://", "postgresql://", 1)) as db:
        if not db.execute("SELECT EXISTS (SELECT FROM lote_importacion WHERE id='integracion-d3')").fetchone()[0]:
            pytest.fail("La instalación no contiene la marca de tests/integration/base_aislada.sql")
