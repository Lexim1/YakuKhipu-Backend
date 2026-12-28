"""Audita migraciones desde un commit histórico fijo sobre bases locales propias."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

import psycopg
from psycopg import sql
from pglast import parse_sql

ROOT = Path(__file__).resolve().parents[1]
BASELINE = '0d6f7e6347698ea7da9e308526fffa2b1415d6e2'
MIGRACIONES = ('20261216_integridad_expediente.sql', '20261220_permisos_expedientes.sql',
               '20261222_reglas_rgt.sql', '20261223_importes_ds06.sql',
               '20261224_duplicados_recepcion.sql', '20261227_permisos_crud_logicos.sql',
               '20261227_administrador_ti.sql', '20261228_oti_alta_eps_y_auditoria.sql')
IMPORTES_DS06 = {'depreciacion_amortizacion', 'impuesto_renta'}
ROL_TI = ('administracion_ti',)
PERMISOS_TI = ('operacion_ti.consultar', 'operacion_ti.mantener', 'usuarios.gestionar')
VISTA_TI = ('administracion_ti',)
SECUENCIAS_NUEVAS = {('seguridad', 'auditoria_ti_id_seq')}


def exigir(condicion, mensaje):
    # Sigue activo con python -O.
    if not condicion:
        raise RuntimeError(mensaje)


def historico(path):
    return subprocess.run(['git', 'show', BASELINE+':'+path], cwd=ROOT,
                          capture_output=True, check=True).stdout.decode('utf-8')


def normalizar_esquema(contenido):
    """Compara AST SQL; solo normaliza varchar literal[] → text[].

    No modifica texto de funciones o constantes. Elimina posiciones del parser,
    conservando valores y semántica salvo esta equivalencia de tipos incorporados.
    """
    contenido = '\n'.join(x for x in contenido.splitlines() if not x.startswith(('\\restrict ', '\\unrestrict ')))
    def limpiar(node):
        if isinstance(node, (list, tuple)):
            return [limpiar(x) for x in node]
        if not isinstance(node, dict):
            return node
        d = {k: limpiar(v) for k,v in node.items()
             if k not in ('location','stmt_location','stmt_len','list_start','list_end')}
        if d.get('@') == 'TypeCast':
            target, arg = d['typeName'], d['arg']
            names = [x['sval'] for x in target['names']]
            if names == ['text'] and target['arrayBounds'] == [{'@':'Integer','ival':-1}] and arg.get('@') == 'A_ArrayExpr':
                elements = arg.get('elements') or []
                def varchar_literal(x):
                    return (x.get('@') == 'TypeCast' and x['arg'].get('@') == 'A_Const'
                        and x['arg'].get('val',{}).get('@') == 'String'
                        and [n['sval'] for n in x['typeName']['names']] == ['pg_catalog','varchar']
                        and not x['typeName']['typmods'] and not x['typeName']['arrayBounds'])
                if elements and all(varchar_literal(x) for x in elements):
                    return {'@':'A_ArrayExpr','elements':[{'@':'TypeCast','arg':x,
                        'typeName':{**target,'arrayBounds':None}} for x in elements]}
        return d
    return json.dumps([limpiar(stmt.stmt()) for stmt in parse_sql(contenido)], sort_keys=True)


class Auditoria:
    def __init__(self):
        exigir(os.environ.get('PGHOST') in ('127.0.0.1', '::1'), 'Solo PGHOST loopback explícito')
        exigir(not os.environ.get('PGHOSTADDR') or os.environ['PGHOSTADDR'] in ('127.0.0.1', '::1'), 'PGHOSTADDR debe ser loopback')
        exigir(not os.environ.get('PGSERVICE'), 'No usar PGSERVICE')
        self.psql = os.environ.get('PSQL', 'psql')
        executable = Path(self.psql)
        self.dump = str(executable.with_name('pg_dump'+executable.suffix)) if executable.parent != Path('.') else 'pg_dump'
        self.restore = str(executable.with_name('pg_restore'+executable.suffix)) if executable.parent != Path('.') else 'pg_restore'
        self.prefijo = 'audit_migracion_'+uuid4().hex[:8]
        self.resultados = []

    def conectar(self, base):
        return psycopg.connect(dbname=base, connect_timeout=10, autocommit=True)

    def registrar(self, caso):
        self.resultados.append(caso)
        print('CORRECTO: '+caso['caso'], flush=True)

    def ejecutar(self, base, *args, check=True):
        return subprocess.run([self.psql, '-X', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose',
                               '-d', base, *args], capture_output=True, text=True, check=check, timeout=180)

    def crear(self, nombre, template='template0'):
        exigir(nombre.startswith(self.prefijo), 'Base fuera del ámbito de prueba')
        with self.conectar('postgres') as db:
            db.execute(sql.SQL('CREATE DATABASE {} TEMPLATE {}').format(sql.Identifier(nombre), sql.Identifier(template)))
        return nombre

    def instalar_historico(self):
        target = self.prefijo+'_base'
        original = historico('sql/yakukhipu_final.sql')
        contenido = original
        # Solo adapta base destino y reutiliza roles globales del clúster de CI.
        # Todo el DDL y los includes provienen del mismo commit histórico.
        for line in original.splitlines():
            if line.startswith('\\ir '):
                include = historico('sql/'+line[4:].strip())
                include = '\n'.join(x for x in include.splitlines() if not x.startswith('CREATE ROLE '))
                contenido = contenido.replace(line, include)
        contenido = contenido.replace('CREATE DATABASE yakukhipu_final ', 'CREATE DATABASE '+target+' ')
        contenido = contenido.replace('\\connect yakukhipu_final', '\\connect '+target)
        contenido = contenido.replace('ON DATABASE yakukhipu_final ', 'ON DATABASE '+target+' ')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'historico.sql'
            path.write_text(contenido, encoding='utf-8')
            result = self.ejecutar('postgres', '-f', str(path), check=False)
            exigir(result.returncode == 0, result.stderr[-2000:])
        self.registrar({'caso': 'origen_historico', 'commit': BASELINE,
                                'instalador_sha256': hashlib.sha256(original.encode()).hexdigest()})
        return target

    def sembrar(self, base):
        with self.conectar(base) as db:
            docs = db.execute('''SELECT DISTINCT ON (t.eps_id) d.id,d.tramite_id,t.eps_id,r.fuente_id
                FROM documento d JOIN tramite t ON t.id=d.tramite_id JOIN registro_fuente r ON r.canonical_id=d.id
                LEFT JOIN propuesta_agente p ON p.documento_id=d.id WHERE p.documento_id IS NULL
                ORDER BY t.eps_id,d.id LIMIT 2''').fetchall()
            exigir(len(docs) == 2, 'Se requieren documentos de dos EPS distintas')
            for n, (doc, tramite, eps, fuente) in enumerate(docs):
                db.execute("INSERT INTO plazo(id,tramite_id,tipo,fuente_id,documento_id,regla) VALUES (%s,%s,'oficio',%s,%s,'Auditoría')",
                           ('audit-plazo-'+str(n), tramite, fuente, doc))
            doc, tramite, eps, _ = docs[0]
            db.execute("INSERT INTO suspension VALUES ('audit-suspension','audit-plazo-0',%s,'2026-01-07','2026-01-08',true)", (doc,))
            db.execute("INSERT INTO prorroga VALUES ('audit-prorroga','audit-plazo-0',%s,'2026-01-08',2,true)", (doc,))
            db.execute('INSERT INTO propuesta_agente(documento_id,tramite_id) VALUES (%s,%s)', (doc, tramite))
            db.execute("INSERT INTO documento_recibido VALUES ('sistema-doc:audit', %s::json, %s)",
                       (json.dumps({'eps_id': eps, 'referencia': 'Auditoría'}), tramite))
            db.execute("INSERT INTO documento_recibido VALUES ('importado:audit', '{\"referencia\":\"Histórico sin EPS\"}', NULL)")
        self.docs = docs

    def columnas(self, base):
        with self.conectar(base) as db:
            return db.execute("""SELECT table_schema,table_name,array_agg(column_name::text ORDER BY ordinal_position)
                FROM information_schema.columns WHERE table_schema IN ('public','seguridad') AND
                (table_schema,table_name) IN (SELECT schemaname,tablename FROM pg_tables)
                GROUP BY table_schema,table_name ORDER BY table_schema,table_name""").fetchall()

    def datos(self, base, columnas, excluir_catalogo_nuevo=False, origen_ds06_decimal=False):
        resultados = {}
        with self.conectar(base) as db:
            for schema, table, cols in columnas:
                expresiones = [sql.Identifier(c) for c in cols]
                if origen_ds06_decimal and (schema, table) == ('public', 'estado_financiero'):
                    # Solo el origen histórico tiene TEXT. Canonizar los dos importes
                    # compara valor exacto, mientras registro_fuente/revision conservan texto.
                    expresiones = [sql.SQL('{}::numeric AS {}').format(col, col)
                                   if name in IMPORTES_DS06 else col
                                   for name, col in zip(cols, expresiones)]
                from app.modules.reglas_rgt import POR_ID
                filtros_nuevos = {
                    ('public', 'regla_plazo'): ('WHERE id <> ALL(%s)', (list(POR_ID),)),
                    ('seguridad', 'rol'): ('WHERE id <> ALL(%s)', (list(ROL_TI),)),
                    ('seguridad', 'permiso'): ('WHERE id <> ALL(%s)', (list(PERMISOS_TI),)),
                    ('seguridad', 'rol_permiso'): ('WHERE rol_id <> ALL(%s)', (list(ROL_TI),)),
                    ('seguridad', 'vista'): ('WHERE id <> ALL(%s)', (list(VISTA_TI),)),
                }
                clausula, parametros = filtros_nuevos.get((schema, table), ('', None)) if excluir_catalogo_nuevo else ('', None)
                statement = sql.SQL("""SELECT count(*),encode(sha256(convert_to(coalesce(
                    string_agg(to_jsonb(t)::text, '' ORDER BY to_jsonb(t)::text),''),'UTF8')),'hex')
                    FROM (SELECT {} FROM {}.{} {}) t""").format(
                    sql.SQL(',').join(expresiones), sql.Identifier(schema), sql.Identifier(table),
                    sql.SQL(clausula))
                resultados[schema+'.'+table] = list(db.execute(statement,parametros).fetchone())
            resultados['_secuencias'] = [
                list(r) for r in db.execute("""SELECT schemaname,sequencename,last_value
                    FROM pg_sequences WHERE schemaname IN ('public','seguridad') ORDER BY 1,2""")
                if not (excluir_catalogo_nuevo and (r[0], r[1]) in SECUENCIAS_NUEVAS)
            ]
        return resultados

    def esquema(self, base):
        result = subprocess.run([self.dump, '--schema-only', '--no-owner', '--no-privileges', '-d', base],
                                capture_output=True, check=True, timeout=90).stdout.decode('utf-8')
        # El identificador aleatorio de psql no forma parte del esquema.
        contenido = normalizar_esquema(result)
        with self.conectar(base) as db:
            acls = db.execute("""SELECT n.nspname,c.relname,c.relacl::text FROM pg_class c
                JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('public','seguridad') ORDER BY 1,2""").fetchall()
        return hashlib.sha256(contenido.encode()).hexdigest(), acls

    def migrar(self, base, name=MIGRACIONES[0], check=True):
        return self.ejecutar(base, '-f', str(ROOT/'sql/migraciones'/name), check=check)

    def fallo_atomico(self, baseline, sufijo, cambio, estado, constraint):
        base = self.crear(self.prefijo+'_'+sufijo, baseline)
        with self.conectar(base) as db:
            db.execute(cambio[0], cambio[1])
        columnas = self.columnas(base)
        antes, esquema = self.datos(base, columnas), self.esquema(base)
        result = self.migrar(base, check=False)
        exigir(result.returncode != 0 and estado in result.stderr, 'Error distinto al esperado: '+result.stderr[-1200:])
        exigir(constraint in result.stderr, 'Falló una restricción distinta')
        exigir(self.esquema(base) == esquema, 'El error dejó DDL o ACL parciales')
        exigir(self.datos(base, columnas) == antes, 'El error modificó datos o secuencias')
        self.registrar({'caso': sufijo, 'sqlstate': estado, 'constraint': constraint, 'rollback': 'DDL y datos idénticos'})

    def restricciones(self, base):
        doc, tramite, eps, _ = self.docs[0]
        ajeno, otro, _, _ = self.docs[1]
        with self.conectar(base) as db:
            for tabla, id_ in (('suspension','audit-suspension'), ('prorroga','audit-prorroga')):
                exigir(db.execute(sql.SQL('SELECT tramite_id FROM {} WHERE id=%s').format(sql.Identifier(tabla)), (id_,)).fetchone()[0] == tramite,
                        'Backfill incorrecto en '+tabla)
            exigir(db.execute("SELECT eps_id FROM documento_recibido WHERE id='sistema-doc:audit'").fetchone()[0] == eps, 'EPS generada incorrecta')
            for statement, parametros, constraint in [
                ("UPDATE suspension SET documento_id=%s WHERE id='audit-suspension'", (ajeno,), 'suspension_documento_expediente'),
                ("UPDATE prorroga SET documento_id=%s WHERE id='audit-prorroga'", (ajeno,), 'prorroga_documento_expediente'),
                ("UPDATE suspension SET tramite_id=%s WHERE id='audit-suspension'", (otro,), 'suspension_plazo_expediente'),
                ("UPDATE prorroga SET tramite_id=%s WHERE id='audit-prorroga'", (otro,), 'prorroga_plazo_expediente'),
                ("UPDATE propuesta_agente SET tramite_id=%s WHERE documento_id=%s", (otro, doc), 'propuesta_documento_expediente'),
                ("UPDATE documento_recibido SET incorporado_a=%s WHERE id='sistema-doc:audit'", (otro,), 'recepcion_tramite_eps'),
            ]:
                try:
                    db.execute(statement, parametros)
                except psycopg.errors.ForeignKeyViolation as exc:
                    exigir(exc.diag.constraint_name == constraint, 'Se rechazó por una FK distinta')
                else:
                    raise RuntimeError('Escritura contradictoria aceptada: '+constraint)
            # Compatibilidad de INSERT/UPDATE antiguos que omiten tramite_id.
            for tabla, campos, valores in [
                ('suspension', 'inicio,fin', "'2026-01-09','2026-01-09'"),
                ('prorroga', 'fecha_notificacion,dias', "'2026-01-09',1"),
            ]:
                # tabla/campos/valores son constantes del caso, no entradas externas.
                db.execute(f"INSERT INTO {tabla}(id,plazo_id,documento_id,{campos}) VALUES ('audit-antiguo','audit-plazo-0',%s,{valores})", (doc,))
                exigir(db.execute(f"SELECT tramite_id FROM {tabla} WHERE id='audit-antiguo'").fetchone()[0] == tramite, 'Trigger INSERT incorrecto')
                db.execute(f"UPDATE {tabla} SET plazo_id='audit-plazo-1',documento_id=%s WHERE id='audit-antiguo'", (ajeno,))
                exigir(db.execute(f"SELECT tramite_id FROM {tabla} WHERE id='audit-antiguo'").fetchone()[0] == otro, 'Trigger UPDATE incorrecto')
            validated = db.execute("""SELECT count(*) FROM pg_constraint WHERE conname IN
                ('propuesta_documento_expediente','suspension_plazo_expediente','suspension_documento_expediente',
                 'prorroga_plazo_expediente','prorroga_documento_expediente','recepcion_eps','recepcion_tramite_eps') AND convalidated""").fetchone()[0]
            exigir(validated == 7, 'Faltan FK validadas')
            for tabla in ('tramite', 'documento', 'fragmento', 'documento_recibido', 'fuente',
                          'lote_importacion', 'registro_fuente', 'publicacion', 'alerta', 'encargo',
                          'conversacion', 'mensaje'):
                exigir(not db.execute("SELECT has_table_privilege('yakukhipu_final_api',%s,'DELETE')", (tabla,)).fetchone()[0], 'DELETE sigue concedido en '+tabla)
            for tabla in ('tramite', 'documento'):
                for permiso in ('SELECT','INSERT','UPDATE'):
                    exigir(db.execute("SELECT has_table_privilege('yakukhipu_final_api',%s,%s)", (tabla, permiso)).fetchone()[0], 'Se perdió '+permiso)
            for tabla in ('fuente', 'lote_importacion'):
                exigir(not db.execute("SELECT has_table_privilege('yakukhipu_final_api',%s,'UPDATE')", (tabla,)).fetchone()[0], 'UPDATE sigue concedido en '+tabla)
        self.registrar({'caso': 'backfill_FK_trigger_privilegios', 'resultado': 'correcto'})

    def run(self):
        baseline = self.instalar_historico()
        self.sembrar(baseline)
        original_cols = self.columnas(baseline)
        antes, anterior = self.datos(baseline, original_cols), self.esquema(baseline)
        valor_decimal = self.datos(baseline, original_cols, origen_ds06_decimal=True)
        from app.modules.reglas_rgt import POR_ID
        with self.conectar(baseline) as db:
            exigir(db.execute('SELECT count(*) FROM regla_plazo WHERE id=ANY(%s)',(list(POR_ID),)).fetchone()[0]==0,
                   'El origen histórico ya contiene IDs del catálogo; no pueden excluirse de la preservación')
            exigir(db.execute('SELECT count(*) FROM seguridad.rol WHERE id=ANY(%s)',(list(ROL_TI),)).fetchone()[0]==0,
                   'El origen histórico ya contiene el rol TI; no puede excluirse de la preservación')
            exigir(db.execute('SELECT count(*) FROM seguridad.permiso WHERE id=ANY(%s)',(list(PERMISOS_TI),)).fetchone()[0]==0,
                   'El origen histórico ya contiene permisos TI; no pueden excluirse de la preservación')
            exigir(db.execute('SELECT count(*) FROM seguridad.vista WHERE id=ANY(%s)',(list(VISTA_TI),)).fetchone()[0]==0,
                   'El origen histórico ya contiene la vista TI; no puede excluirse de la preservación')
            exigir(db.execute("SELECT to_regclass('seguridad.auditoria_ti')").fetchone()[0] is None,
                   'El origen histórico ya contiene seguridad.auditoria_ti')
        migrated = self.crear(self.prefijo+'_valida', baseline)
        for migration in MIGRACIONES:
            self.migrar(migrated, migration)
        exigir(self.datos(migrated, original_cols,excluir_catalogo_nuevo=True) == valor_decimal,
               'Cambió algún valor o secuencia preexistente')
        with self.conectar(migrated) as db:
            exigir(db.execute('SELECT count(*) FROM regla_plazo WHERE id=ANY(%s)',(list(POR_ID),)).fetchone()[0]==len(POR_ID),
                   'No se instaló el catálogo normativo previsto')
            exigir(db.execute('SELECT count(*) FROM seguridad.rol WHERE id=ANY(%s)',(list(ROL_TI),)).fetchone()[0]==len(ROL_TI),
                   'No se instaló el rol Administrador TI')
            exigir(db.execute('SELECT count(*) FROM seguridad.rol_permiso WHERE rol_id=ANY(%s)',(list(ROL_TI),)).fetchone()[0]==len(PERMISOS_TI),
                   'No se instalaron los permisos de Administrador TI')
            exigir(db.execute('SELECT count(*) FROM seguridad.vista WHERE id=ANY(%s)',(list(VISTA_TI),)).fetchone()[0]==len(VISTA_TI),
                   'No se instaló la vista Administrador TI')
            exigir(db.execute("SELECT to_regclass('seguridad.auditoria_ti')").fetchone()[0] is not None,
                   'No se instaló la tabla seguridad.auditoria_ti')
        self.registrar({'caso':'alta_catalogo_prevista','reglas_nuevas':len(POR_ID),'tabla':'public.regla_plazo'})
        self.registrar({'caso': 'preservacion_todas_tablas', 'tablas': len(original_cols), 'datos': valor_decimal})
        self.registrar({'caso': 'mapeo_ds06', 'columnas': sorted(IMPORTES_DS06),
                        'resultado': 'Valor decimal y NULL preservados, texto de procedencia intacto'})
        exigir(self.esquema(migrated) == self.esquema('yakukhipu_final'), 'El esquema actualizado difiere de la instalación nueva candidata')
        self.registrar({'caso': 'equivalencia_instalacion_nueva', 'resultado': 'esquema y ACL idénticos'})
        self.restricciones(migrated)
        schema = self.esquema(migrated)
        values = self.datos(migrated, self.columnas(migrated))
        repeated = self.migrar(migrated, check=False)
        exigir(repeated.returncode != 0 and '42710' in repeated.stderr and 'propuesta_documento_expediente' in repeated.stderr, 'Reaplicación falló por otra causa')
        exigir(self.esquema(migrated) == schema and self.datos(migrated, self.columnas(migrated)) == values, 'Reaplicación no atómica')
        self.migrar(migrated, MIGRACIONES[1])
        exigir(self.esquema(migrated) == schema, 'Permisos no idempotentes')
        self.migrar(migrated, '20261223_importes_ds06.sql')
        exigir(self.esquema(migrated) == schema and self.datos(migrated, self.columnas(migrated)) == values,
               'Reaplicar tipos DS06 alteró el esquema o el contenido')
        self.migrar(migrated, '20261224_duplicados_recepcion.sql')
        exigir(self.esquema(migrated) == schema and self.datos(migrated, self.columnas(migrated)) == values,
               'Reaplicar índice de duplicados alteró el esquema o el contenido')
        self.migrar(migrated, '20261227_permisos_crud_logicos.sql')
        exigir(self.esquema(migrated) == schema and self.datos(migrated, self.columnas(migrated)) == values,
               'Reaplicar permisos CRUD lógicos alteró el esquema o el contenido')
        self.migrar(migrated, '20261227_administrador_ti.sql')
        exigir(self.esquema(migrated) == schema and self.datos(migrated, self.columnas(migrated)) == values,
               'Reaplicar Administrador TI alteró el esquema o el contenido')
        self.migrar(migrated, '20261228_oti_alta_eps_y_auditoria.sql')
        exigir(self.esquema(migrated) == schema and self.datos(migrated, self.columnas(migrated)) == values,
               'Reaplicar alta EPS y auditoría TI alteró el esquema o el contenido')
        self.registrar({'caso': 'reaplicacion', 'integridad': '42710 sin cambios', 'permisos': 'idempotente'})
        ds06_invalido = self.crear(self.prefijo+'_ds06_invalido', baseline)
        with self.conectar(ds06_invalido) as db:
            filas = db.execute("""UPDATE estado_financiero SET impuesto_renta='sin sustento'
                WHERE canonical_id=(SELECT min(canonical_id) FROM estado_financiero)""").rowcount
            exigir(filas == 1, 'No hay una fila histórica de DS06 para probar')
        datos_invalidos = self.datos(ds06_invalido, original_cols)
        esquema_invalido = self.esquema(ds06_invalido)
        rechazada = self.migrar(ds06_invalido, '20261223_importes_ds06.sql', check=False)
        exigir(rechazada.returncode != 0 and '22018' in rechazada.stderr, 'Se aceptó un importe DS06 inválido')
        exigir(self.esquema(ds06_invalido) == esquema_invalido
               and self.datos(ds06_invalido, original_cols) == datos_invalidos,
               'La migración DS06 inválida dejó cambios parciales')
        self.registrar({'caso': 'ds06_texto_invalido', 'sqlstate': '22018', 'rollback': 'DDL y datos idénticos'})
        doc, tramite, _, _ = self.docs[0]
        ajeno, otro, _, _ = self.docs[1]
        for args in [
            ('propuesta_invalida', ('UPDATE propuesta_agente SET tramite_id=%s WHERE documento_id=%s', (otro,doc)), '23503','propuesta_documento_expediente'),
            ('suspension_invalida', ("UPDATE suspension SET documento_id=%s WHERE id='audit-suspension'", (ajeno,)), '23503','suspension_documento_expediente'),
            ('prorroga_invalida', ("UPDATE prorroga SET documento_id=%s WHERE id='audit-prorroga'", (ajeno,)), '23503','prorroga_documento_expediente'),
            ('recepcion_invalida', ("UPDATE documento_recibido SET datos='{}' WHERE id='sistema-doc:audit'", ()), '23514','recepcion_operativa_con_eps'),
        ]:
            self.fallo_atomico(baseline, *args)
        locked = self.crear(self.prefijo+'_bloqueo', baseline)
        with self.conectar(locked) as db:
            db.autocommit = False
            db.execute('LOCK TABLE suspension IN ACCESS EXCLUSIVE MODE')
            result = self.migrar(locked, check=False)
            exigir(result.returncode != 0 and '55P03' in result.stderr, 'No se respetó lock_timeout')
            db.rollback()
        exigir(self.esquema(locked) == anterior and self.datos(locked, original_cols) == antes, 'Bloqueo dejó cambios parciales')
        self.registrar({'caso': 'lock_timeout', 'sqlstate': '55P03', 'rollback': 'completo'})
        # Recuperación del respaldo ANTERIOR, no solo del esquema ya migrado.
        with tempfile.TemporaryDirectory() as directory:
            archive = str(Path(directory)/'antes.dump')
            subprocess.run([self.dump, '-Fc', '-d', baseline, '-f', archive], check=True, capture_output=True, timeout=120)
            restored = self.crear(self.prefijo+'_recuperada')
            subprocess.run([self.restore, '--exit-on-error', '-d', restored, archive], check=True, capture_output=True, timeout=120)
        exigir(self.datos(restored, original_cols) == antes and self.esquema(restored) == anterior, 'Recuperación anterior incompleta')
        self.registrar({'caso': 'recuperacion_pre_migracion', 'resultado': 'datos, secuencias, esquema y ACL idénticos'})
        return {'baseline': BASELINE, 'bases_prefijo': self.prefijo, 'resultado': 'correcto', 'casos': self.resultados}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--report', type=Path, default=ROOT/'scripts/salidas/auditoria_migraciones.json')
    args = parser.parse_args()
    resultado = Auditoria().run()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Informe: '+str(args.report), flush=True)


if __name__ == '__main__':
    main()
