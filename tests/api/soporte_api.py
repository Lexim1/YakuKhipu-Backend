"""Dobles de persistencia para pruebas HTTP; no crea ni conecta ninguna BD.

Evalúa expresiones ORM básicas de permisos y estado. No prueba SQL ni transacciones PostgreSQL.
"""
from collections import defaultdict
from types import SimpleNamespace
from sqlalchemy.sql.elements import BinaryExpression,BooleanClauseList,BindParameter,TextClause,Null,True_,False_
from sqlalchemy.sql import operators


class Result(list):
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
                self.tablas['respuesta_cache'].clear()
                return Result()
            if 'FROM procesamiento_pdf GROUP BY estado' in sql:
                conteo = defaultdict(int)
                for f in self.tablas['procesamiento_pdf'].values():
                    conteo[f['estado']] += 1
                return Result([{'estado': k, 'total': v} for k, v in conteo.items()])
            if 'FROM propuesta_agente GROUP BY estado' in sql:
                return Result()
            if 'FROM calendario_dia WHERE validado' in sql:
                return Result([{'dias_validados': 0, 'desde': None, 'hasta': None}])
            if 'FROM error_calidad_datos' in sql:
                return Result([0])
            if 'FROM seguridad.identidad_oidc' in sql:
                return Result(list(self.tablas['identidad_oidc'].keys()))
            if 'SELECT recepcion_id, estado, intentos' in sql and 'FROM procesamiento_pdf' in sql:
                orden = {'fallido': 0, 'procesando': 1, 'pendiente': 2}
                filas = sorted(self.tablas['procesamiento_pdf'].values(), key=lambda f: orden.get(f['estado'], 3))
                return Result([{
                    'recepcion_id': f['recepcion_id'], 'estado': f['estado'],
                    'intentos': f.get('intentos', 0), 'bytes': f.get('bytes', 0),
                    'creado': f.get('creado'), 'tomado': f.get('tomado'), 'error': f.get('error'),
                } for f in filas[:50]])
            if sql == 'SELECT estado FROM procesamiento_pdf WHERE recepcion_id=:id':
                fila = self.tablas['procesamiento_pdf'].get(params['id'])
                return Result([fila['estado']]) if fila else Result()
            if sql.startswith("UPDATE procesamiento_pdf SET estado='pendiente'"):
                fila = self.tablas['procesamiento_pdf'].get(params['id'])
                if fila and fila['estado'] == 'fallido':
                    fila['estado'] = 'pendiente'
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
