import os
from datetime import date
from decimal import Decimal
from uuid import uuid4
import pytest

def test_d3_finanzas_fuentes_y_ambito_real(monkeypatch):
    url=os.environ.get('VERIFY_DATABASE_URL')
    if not url:pytest.skip('Requiere copia QA PostgreSQL')
    from sqlalchemy import create_engine,select,text
    from sqlalchemy.orm import Session
    from app.models import Usuario
    from app.auth.sesion import actor_de
    from app.modules.finanzas import resumen,ficha_eps
    from app.core.errores import NoEncontrado
    from app.core.config import settings
    monkeypatch.setattr(settings, 'app_env', 'qa')
    engine=create_engine(url)
    with engine.connect() as connection:
        tx=connection.begin();connection.execute(text('SET TRANSACTION READ ONLY'))
        with Session(bind=connection) as db:
            user=db.scalars(select(Usuario).where(Usuario.rol_id=='jefatura_dre',Usuario.activo.is_(True))).first()
            actor=actor_de(user,db);d=resumen(db,actor,date(2026,11,20))
            assert d['total']['programado']>0
            assert any(r['x']=='2026-T3' for r in d['ejecucion_trimestral'])
            assert any(r['x']=='2026-10' for r in d['fondos'])
            assert any('2026T3' in name for name in d['archivos_fuente'])
            assert d['variacion_trimestral_pct'] is None
            with pytest.raises(NoEncontrado):ficha_eps(db,actor,'eps-que-no-existe',date(2026,11,20))
            # El lector técnico no necesita superusuario para las lecturas de finanzas.
            connection.execute(text('SET LOCAL ROLE yakukhipu_final_api'))
            assert resumen(db,actor,date(2026,11,20))['total']==d['total']
        tx.rollback()
    engine.dispose()


def test_finanzas_produccion_excluye_muestras_y_preserva_importes(monkeypatch):
    url = os.environ.get('VERIFY_DATABASE_URL')
    if not url:
        pytest.skip('Requiere una copia PostgreSQL aislada')
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from app.core.config import settings
    from app.modules.finanzas import load
    from app.modules.operaciones import registrar_procedencia

    engine = create_engine(url)
    prefijo = 'prueba-finanzas-' + uuid4().hex[:12]
    with engine.connect() as connection:
        tx = connection.begin()
        try:
            with Session(bind=connection) as db:
                eps_id = db.execute(text('SELECT id FROM eps ORDER BY id LIMIT 1')).scalar_one()
                importes = {'dataset': Decimal('12.34'), 'caso_real': Decimal('45.67')}
                for tipo, importe in importes.items():
                    identificador = prefijo + '-' + tipo
                    registrar_procedencia(db, identificador, 'b' * 64, '{}')
                    db.execute(text('UPDATE fuente SET source_type=:tipo WHERE id=:id'),
                               {'tipo': tipo, 'id': identificador})
                    db.execute(text('INSERT INTO proyecto_inversion(eps_id,cod_proyecto) VALUES (:eps,:codigo)'),
                               {'eps': eps_id, 'codigo': identificador})
                    db.execute(text('''INSERT INTO programa_inversion
                        (canonical_id,eps_id,cod_proyecto,anio,tipo_periodo,monto_programado_vigente)
                        VALUES (:id,:eps,:id,2026,'vigente',:importe)'''),
                        {'id': identificador, 'eps': eps_id, 'importe': importe})
                db.execute(text('SET LOCAL ROLE yakukhipu_final_api'))
                for entorno, esperados in [('production', {'caso_real'}), ('qa', set(importes))]:
                    monkeypatch.setattr(settings, 'app_env', entorno)
                    filas = load(db, 'programa_inversion', [eps_id])
                    observados = {r['canonical_id']: r['monto_programado_vigente'] for r in filas
                                  if r['canonical_id'].startswith(prefijo)}
                    assert observados == {prefijo + '-' + tipo: importes[tipo] for tipo in esperados}
        finally:
            tx.rollback()
    engine.dispose()
