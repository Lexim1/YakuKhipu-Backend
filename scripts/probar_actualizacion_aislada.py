"""Prueba actualización sin tocar bases existentes. Requiere PGHOST loopback y psql."""
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4


def main():
    if os.environ.get('PGHOST') not in ('127.0.0.1', '::1'):
        raise SystemExit('Solo se permite PostgreSQL local desechable')
    psql = os.environ.get('PSQL', 'psql')
    root = Path(__file__).resolve().parents[1]
    target = 'actualizacion_aislada_' + uuid4().hex[:8]
    def ejecutar(db, *args, check=True):
        return subprocess.run([psql, '-X', '-v', 'ON_ERROR_STOP=1', '-d', db, *args],
                              capture_output=True, text=True, check=check)
    # Conserva datos y estructura anteriores a las dos últimas migraciones.
    sql = (root/'sql/yakukhipu_final.sql').read_text(encoding='utf-8')
    migrations = ('20261216_integridad_expediente.sql', '20261220_permisos_expedientes.sql')
    for name in migrations:
        sql = sql.replace('\\ir migraciones/'+name, '')
    sql = sql.replace('CREATE DATABASE yakukhipu_final ', f'CREATE DATABASE {target} ')
    sql = sql.replace('\\connect yakukhipu_final', '\\connect '+target)
    sql = sql.replace('ON DATABASE yakukhipu_final ', f'ON DATABASE {target} ')
    # Reutiliza los roles globales del clúster desechable sin intentar recrearlos.
    for line in list(sql.splitlines()):
        if line.startswith('\\ir '):
            include = (root/'sql'/line[4:].strip()).read_text(encoding='utf-8')
            include = '\n'.join(x for x in include.splitlines() if not x.startswith('CREATE ROLE '))
            include = include.replace('ON DATABASE yakukhipu_final ', f'ON DATABASE {target} ')
            sql = sql.replace(line, include)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)/'anterior.sql'
        path.write_text(sql, encoding='utf-8')
        result = ejecutar('postgres', '-f', str(path), check=False)
        if result.returncode:
            raise RuntimeError(result.stderr[-1500:])
    query = "SELECT count(*), md5(string_agg(to_jsonb(t)::text, '' ORDER BY id)) FROM tramite t"
    before = ejecutar(target, '-Atc', query).stdout
    for name in migrations:
        ejecutar(target, '-f', str(root/'sql/migraciones'/name))
    assert ejecutar(target, '-Atc', query).stdout == before, 'Se alteraron expedientes durante la migración'
    # El script de integridad es de una sola aplicación; el segundo intento falla
    # antes de cambiar nada, y toda su transacción se revierte.
    assert ejecutar(target, '-f', str(root/'sql/migraciones'/migrations[0]), check=False).returncode != 0
    assert ejecutar(target, '-Atc', query).stdout == before
    print('Actualización y fallo por reaplicación: correctos; expedientes preservados. Base: '+target)


if __name__ == '__main__':
    main()
