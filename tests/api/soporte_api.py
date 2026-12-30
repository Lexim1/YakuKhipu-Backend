"""Dobles de persistencia para pruebas HTTP; no crea ni conecta ninguna BD.

Evalúa expresiones ORM básicas de permisos y estado. No prueba SQL ni transacciones PostgreSQL.
"""
from collections import defaultdict
from types import SimpleNamespace
from sqlalchemy.sql.elements import BinaryExpression,BooleanClauseList,BindParameter,TextClause,Null,True_,False_
from sqlalchemy.sql import operators


class Result(list):
    def __init__(self, items=(), *, rowcount=None):
        super().__init__(items)
        self.rowcount = len(self) if rowcount is None else rowcount

    def all(self): return list(self)
    def first(self): return self[0] if self else None
    def one_or_none(self): return self[0] if len(self) == 1 else (None if not self else (_ for _ in ()).throw(AssertionError('Múltiples filas')))
    def mappings(self): return self
    def scalars(self): return self
    def scalar(self): return self.first()


class Memoria:
    def __init__(self):
        self.tablas=defaultdict(dict)
        self.commits=0
        self.rollbacks=0

    def add(self,obj):
        table=type(obj).__tablename__
        for col in type(obj).__table__.columns:
            if getattr(obj, col.key, None) is None and col.default is not None and not callable(col.default.arg):
                setattr(obj, col.key, col.default.arg)
        if getattr(obj,'id',None) is None: obj.id=len(self.tablas[table])+1
        self.tablas[table][obj.id]=obj

    def get(self,model,key,**_opciones): return self.tablas[model.__tablename__].get(key)
    def flush(self): pass
    def refresh(self,obj): pass
    def commit(self): self.commits+=1
    def rollback(self): self.rollbacks+=1
    def close(self): pass
    def merge(self,obj):
        if not getattr(obj,'id',None): obj.id=obj.clave
        self.add(obj)

    def _value(self,expr,row):
        if isinstance(expr,BindParameter): return expr.value
        if isinstance(expr,Null): return None
        if isinstance(expr,True_): return True
        if isinstance(expr,False_): return False
        table=getattr(getattr(expr,'table',None),'name',None)
        if table and table!=type(row).__tablename__:
            key=getattr(row,{'tramite':'tramite_id','documento':'documento_id'}.get(table,''),None)
            row=self.tablas[table].get(key)
        return getattr(row,expr.key,None)

    def _matches(self,expr,row):
        if isinstance(expr,TextClause): return True  # presencia fuente: cubierta en prueba PostgreSQL
        if isinstance(expr,BooleanClauseList): return all(self._matches(c,row) for c in expr.clauses)
        if isinstance(expr,BinaryExpression):
            left,right=self._value(expr.left,row),self._value(expr.right,row)
            ops={operators.eq:lambda:left==right,operators.ne:lambda:left!=right,
                 operators.is_:lambda:left is right,operators.is_not:lambda:left is not right,
                 operators.in_op:lambda:left in right,operators.not_in_op:lambda:left not in right}
            return ops[expr.operator]()
        raise AssertionError(f'Expresión no soportada por el doble: {expr}')

    def scalars(self,query):
        desc=query.column_descriptions[0]
        model=desc['entity']
        rows=[r for r in self.tablas[model.__tablename__].values() if all(self._matches(e,r) for e in query._where_criteria)]
        for order in reversed(query._order_by_clauses):
            base=getattr(order,'element',order)
            rows.sort(key=lambda r:(self._value(base,r) is None,self._value(base,r)),reverse=getattr(order,'modifier',None)==operators.desc_op)
        if query._limit_clause is not None: rows=rows[:query._limit_clause.value]
        if desc['expr'] is not model: rows=[self._value(desc['expr'],r) for r in rows]
        return Result(rows)

    def scalar(self, query, params=None):
        return self.execute(query, params).scalar()

    def execute(self,query,params=None):
        if isinstance(query,TextClause):
            sql=str(query)
            if sql.startswith('SELECT presente'): return Result([True])
            if sql == 'SELECT 1': return Result([1])
            if sql == 'DELETE FROM respuesta_cache':
                n = len(self.tablas['respuesta_cache'])
                self.tablas['respuesta_cache'].clear()
                return Result([], rowcount=n)
            if 'FROM respuesta_cache' in sql and 'count(*)' in sql:
                return Result([len(self.tablas['respuesta_cache'])])
            if 'FROM usuario' in sql and 'GROUP BY rol_id' in sql:
                por_rol = defaultdict(lambda: {'total': 0, 'activos': 0})
                for u in self.tablas['usuario'].values():
                    por_rol[u.rol_id]['total'] += 1
                    if u.activo:
                        por_rol[u.rol_id]['activos'] += 1
                return Result([{'rol_id': r, **d} for r, d in sorted(por_rol.items())])
            if 'SELECT count(*)::int FROM usuario' in sql:
                return Result([len(self.tablas['usuario'])])
            if 'FROM usuario u' in sql and 'LEFT JOIN eps e' in sql:
                from datetime import datetime, timezone
                ahora = datetime.now(timezone.utc)
                usuarios = sorted(self.tablas['usuario'].values(),
                                  key=lambda u: (u.perfil, u.rol_id, u.nombre_visible, u.id))
                slice_u = usuarios[params['offset']:params['offset'] + params['limit']]
                filas = []
                for u in slice_u:
                    eps = self.tablas['eps'].get(u.eps_id) if u.eps_id else None
                    tiene_oidc = any(r['usuario_id'] == u.id for r in self.tablas['identidad_oidc'].values())
                    ses_activas = sum(
                        1 for s in self.tablas['sesion'].values()
                        if s.usuario_id == u.id and s.revocada_en is None and s.vence > ahora
                    )
                    filas.append({
                        'id': u.id, 'nombre_visible': u.nombre_visible, 'perfil': u.perfil,
                        'rol_id': u.rol_id, 'eps_id': u.eps_id, 'eps': eps.nombre if eps else None,
                        'activo': bool(u.activo), 'alta_id': getattr(u, 'alta_id', None),
                        'correo': getattr(u, 'correo', None), 'tiene_oidc': tiene_oidc,
                        'sesiones_activas': ses_activas,
                    })
                return Result(filas)
            if 'FROM seguridad.sesion' in sql and 'count(*)' in sql:
                from datetime import datetime, timezone
                ahora = datetime.now(timezone.utc)
                n = sum(1 for s in self.tablas['sesion'].values() if s.revocada_en is None and s.vence > ahora)
                return Result([n])
            if 'FROM seguridad.sesion s' in sql and 'LEFT JOIN usuario u' in sql:
                from datetime import datetime, timezone
                ahora = datetime.now(timezone.utc)
                activas = sorted(
                    [s for s in self.tablas['sesion'].values() if s.revocada_en is None and s.vence > ahora],
                    key=lambda s: s.creada, reverse=True,
                )
                slice_s = activas[params['offset']:params['offset'] + params['limit']]
                filas = []
                for s in slice_s:
                    u = self.tablas['usuario'].get(s.usuario_id)
                    filas.append({
                        'id': str(s.id), 'usuario_id': s.usuario_id,
                        'nombre_visible': u.nombre_visible if u else s.usuario_id,
                        'perfil': u.perfil if u else None, 'rol_id': u.rol_id if u else None,
                        'creada': s.creada, 'vence': s.vence, 'oidc': bool(s.oidc_sid),
                    })
                return Result(filas)
            if 'FROM procesamiento_pdf GROUP BY estado' in sql:
                conteo = defaultdict(int)
                for f in self.tablas['procesamiento_pdf'].values():
                    conteo[f['estado']] += 1
                return Result([{'estado': k, 'total': v} for k, v in conteo.items()])
            if 'AS estancados' in sql and 'FROM procesamiento_pdf' in sql:
                from datetime import datetime, timedelta, timezone
                ahora = datetime.now(timezone.utc)
                estancados = 0
                agotados = 0
                antiguedades = []
                max_reenc = int((params or {}).get('max_reenc', 3))
                for f in self.tablas['procesamiento_pdf'].values():
                    if f['estado'] == 'procesando' and f.get('tomado'):
                        tom = f['tomado']
                        tom_dt = datetime.fromisoformat(tom) if isinstance(tom, str) else tom
                        if tom_dt.tzinfo is None:
                            tom_dt = tom_dt.replace(tzinfo=timezone.utc)
                        if tom_dt < ahora - timedelta(minutes=20):
                            estancados += 1
                    if f['estado'] == 'fallido' and int(f.get('reencolados', 0)) >= max_reenc:
                        agotados += 1
                    if f['estado'] == 'pendiente' and f.get('creado'):
                        cr = f['creado']
                        cr_dt = datetime.fromisoformat(cr) if isinstance(cr, str) else cr
                        if cr_dt.tzinfo is None:
                            cr_dt = cr_dt.replace(tzinfo=timezone.utc)
                        antiguedades.append(max(0, int((ahora - cr_dt).total_seconds())))
                return Result([{
                    'estancados': estancados,
                    'agotados': agotados,
                    'antiguedad_pendiente_seg': max(antiguedades) if antiguedades else None,
                }])
            if 'SELECT clave FROM procesamiento_pdf WHERE clave = ANY(:claves)' in sql:
                claves = set((params or {}).get('claves') or [])
                encontradas = [
                    f['clave'] for f in self.tablas['procesamiento_pdf'].values()
                    if f.get('clave') in claves
                ]
                return Result(encontradas)
            if 'SELECT count(*)::int FROM procesamiento_pdf' in sql:
                return Result([len(self.tablas['procesamiento_pdf'])])
            if 'FROM propuesta_agente GROUP BY estado' in sql:
                return Result()
            if 'FROM propuesta_agente' in sql and 'documento_id = ANY(:doc_ids)' in sql:
                doc_ids = set((params or {}).get('doc_ids') or [])
                tid = (params or {}).get('id')
                filas = [
                    dict(f) for f in self.tablas['propuesta_agente'].values()
                    if f.get('tramite_id') == tid
                    and f.get('documento_id') in doc_ids
                    and f.get('estado') in ('pendiente', 'procesando', 'lista', 'aceptada')
                ]
                return Result(filas)
            if 'FROM calendario_dia WHERE validado' in sql:
                return Result([{'dias_validados': 0, 'desde': None, 'hasta': None}])
            if 'FROM error_calidad_datos' in sql:
                return Result([0])
            if 'SELECT issuer, subject FROM seguridad.identidad_oidc WHERE usuario_id' in sql:
                for row in self.tablas['identidad_oidc'].values():
                    if row['usuario_id'] == params['id']:
                        return Result([{'issuer': row['issuer'], 'subject': row['subject']}])
                return Result()
            if 'SELECT usuario_id FROM seguridad.identidad_oidc WHERE issuer' in sql:
                row = self.tablas['identidad_oidc'].get((params['issuer'], params['subject']))
                return Result([row['usuario_id']]) if row else Result()
            if 'INSERT INTO seguridad.identidad_oidc' in sql:
                clave = (params['issuer'], params['subject'])
                if clave in self.tablas['identidad_oidc'] or any(
                    r['usuario_id'] == params['usuario_id'] for r in self.tablas['identidad_oidc'].values()
                ):
                    from sqlalchemy.exc import IntegrityError
                    raise IntegrityError(sql, params, Exception('duplicado'))
                self.tablas['identidad_oidc'][clave] = dict(params)
                return Result()
            if 'INSERT INTO seguridad.auditoria_ti' in sql:
                import json as _json
                from datetime import datetime, timezone
                aid = len(self.tablas['auditoria_ti']) + 1
                self.tablas['auditoria_ti'][aid] = {
                    'id': aid,
                    'actor_id': params['actor_id'],
                    'accion': params['accion'],
                    'objetivo_tipo': params['objetivo_tipo'],
                    'objetivo_id': params['objetivo_id'],
                    'eps_id': params['eps_id'],
                    'alta_id': params['alta_id'] or None,
                    'motivo': params['motivo'],
                    'estado_anterior': _json.loads(params['estado_anterior']) if params['estado_anterior'] else None,
                    'estado_nuevo': _json.loads(params['estado_nuevo']) if params['estado_nuevo'] else None,
                    'resultado': params['resultado'],
                    'registrado': datetime.now(timezone.utc),
                }
                return Result()
            if 'SELECT count(*)::int FROM seguridad.auditoria_ti' in sql:
                return Result([len(self.tablas['auditoria_ti'])])
            if 'FROM seguridad.auditoria_ti a' in sql:
                rows = sorted(self.tablas['auditoria_ti'].values(), key=lambda r: (r['registrado'], r['id']), reverse=True)
                slice_a = rows[params['offset']:params['offset'] + params['limit']]
                salida = []
                for r in slice_a:
                    u = self.tablas['usuario'].get(r['actor_id'])
                    salida.append({**r, 'actor_nombre': u.nombre_visible if u else r['actor_id']})
                return Result(salida)
            if 'SELECT recepcion_id, estado, intentos, intentos_totales' in sql and 'FROM procesamiento_pdf' in sql:
                orden = {'fallido': 0, 'procesando': 1, 'pendiente': 2}
                filas = sorted(self.tablas['procesamiento_pdf'].values(), key=lambda f: orden.get(f['estado'], 3))
                slice_f = filas[params['offset']:params['offset'] + params['limit']]
                return Result([{
                    'recepcion_id': f['recepcion_id'], 'estado': f['estado'],
                    'intentos': f.get('intentos', 0),
                    'intentos_totales': f.get('intentos_totales', f.get('intentos', 0)),
                    'reencolados': f.get('reencolados', 0),
                    'bytes': f.get('bytes', 0),
                    'creado': f.get('creado'), 'tomado': f.get('tomado'), 'error': f.get('error'),
                } for f in slice_f])
            if 'SELECT estado, intentos, intentos_totales, reencolados FROM procesamiento_pdf' in sql:
                fila = self.tablas['procesamiento_pdf'].get(params['id'])
                if not fila:
                    return Result()
                return Result([{
                    'estado': fila['estado'],
                    'intentos': fila.get('intentos', 0),
                    'intentos_totales': fila.get('intentos_totales', fila.get('intentos', 0)),
                    'reencolados': fila.get('reencolados', 0),
                }])
            if "SET estado='pendiente', intentos=0, reencolados=reencolados+1" in sql:
                fila = self.tablas['procesamiento_pdf'].get(params['id'])
                if fila and fila['estado'] == 'fallido':
                    fila['estado'] = 'pendiente'
                    fila['intentos'] = 0
                    fila['reencolados'] = fila.get('reencolados', 0) + 1
                    fila['error'] = None
                    fila['tomado'] = None
                return Result()
            if sql.startswith('SELECT EXISTS(SELECT FROM regla_plazo'): return Result([False])
            if 'FROM plazo p JOIN tramite t' in sql or 'FROM procedimiento_fuente' in sql: return Result()
            if sql.startswith('SELECT DISTINCT etapa,tipo FROM plazo WHERE'): return Result()
            if sql.startswith('SELECT etapa FROM plazo WHERE'): return Result()
            if sql.startswith('INSERT INTO procesamiento_pdf'):
                self.tablas['procesamiento_pdf'][params['id']] = {
                    'recepcion_id': params['id'], 'clave': params['clave'], 'sha256': params['sha256'],
                    'bytes': params['bytes'], 'estado': 'pendiente', 'error': None, 'paginas': None,
                }
                return Result()
            if sql.startswith('SELECT sha256 FROM procesamiento_pdf WHERE recepcion_id=:id'):
                fila = self.tablas['procesamiento_pdf'].get(params['id'])
                return Result([fila['sha256']]) if fila else Result()
            if 'FROM procesamiento_pdf WHERE recepcion_id=:id' in sql:
                fila = self.tablas['procesamiento_pdf'].get(params['id'])
                if not fila:
                    return Result()
                if 'paginas->0' in sql:
                    pags = fila.get('paginas') or []
                    return Result([pags[0]['texto']]) if pags and fila.get('estado') == 'listo' else Result()
                pags = fila.get('paginas')
                return Result([{'estado': fila['estado'], 'error': fila['error'],
                                'paginas': pags if 'jsonb_array_length' not in sql else (len(pags) if pags is not None else None)}])
            if 'FROM procesamiento_pdf p JOIN documento_recibido d ON d.id = p.recepcion_id' in sql:
                coinc = []
                for rid, fila in self.tablas['procesamiento_pdf'].items():
                    doc = self.tablas['documento_recibido'].get(rid)
                    if not doc or getattr(doc, 'estado', 'pendiente') != 'pendiente':
                        continue
                    if (fila['sha256'] == params['sha256'] and doc.datos.get('eps_id') == params['eps_id']
                            and (params.get('excluir') is None or rid != params['excluir'])):
                        coinc.append({'id': rid, 'titulo': doc.datos.get('titulo'),
                                      'referencia': doc.datos.get('referencia'),
                                      'fecha_documento': doc.datos.get('fecha_documento'),
                                      'incorporado_a': doc.incorporado_a})
                return Result(coinc[:5])
            if 'FROM documento d JOIN procesamiento_pdf p ON p.recepcion_id = d.id' in sql:
                for did, doc in self.tablas['documento'].items():
                    fila = self.tablas['procesamiento_pdf'].get(did)
                    if (fila and doc.tramite_id == params['tramite_id'] and fila['sha256'] == params['sha256']
                            and doc.estado_validacion not in ('anulado', 'reemplazado')):
                        return Result([{'id': did, 'titulo': doc.titulo, 'referencia': doc.referencia}])
                return Result()
            if sql.startswith('INSERT INTO'): return Result()
            raise AssertionError(f'SQL no sustituido en esta prueba: {sql[:100]}')
        if hasattr(query,'column_descriptions'):
            model=query.column_descriptions[0]['entity']
            rows=[r for r in self.tablas[model.__tablename__].values() if all(self._matches(e,r) for e in query._where_criteria)]
            return Result([tuple(self._value(c,r) for c in query.selected_columns) for r in rows])
        # limpieza de caché (DELETE), sin datos fuente
        return Result()
