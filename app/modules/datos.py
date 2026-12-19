"""Proyecciones consultadas de PostgreSQL, sin leer CSV ni semillas en requests."""
from sqlalchemy import text
from ..core.config import settings


def contexto(db, tramite):
    tables = ('programa_inversion','ejecucion_inversion','fondo_inversion','estado_financiero','meta_gestion')
    result = {}
    for table in tables:
        rows=db.execute(text(f'''SELECT x.*, r.source_hash, f.source_file, f.source_type
            FROM {table} x JOIN registro_fuente r ON r.canonical_id=x.canonical_id
            JOIN fuente f ON f.id=r.fuente_id WHERE x.eps_id=:eps AND r.presente
            AND (:incluir_muestra OR f.source_type IN ('caso_real','sistema'))'''),
            {'eps':tramite.eps_id,'incluir_muestra':settings.app_env != 'production'}).mappings().all()
        result[table]=[dict(r) for r in rows]
    result['nota']='Contexto por EPS; no demuestra causalidad ni ejecución de una decisión específica.'
    row=db.execute(text('''SELECT p.*,r.source_hash,f.source_file FROM procedimiento_fuente p
        JOIN registro_fuente r ON r.canonical_id=p.canonical_id JOIN fuente f ON f.id=r.fuente_id
        WHERE p.tramite_id=:id AND r.presente AND (:incluir_muestra OR f.source_type IN ('caso_real','sistema'))'''),
        {'id':tramite.id,'incluir_muestra':settings.app_env != 'production'}).mappings().first()
    result['procedimiento']=dict(row) if row else None
    return result


def proyeccion(db, tramite):
    provenance = db.execute(text('''SELECT r.source_record_id, f.source_type, f.source_file, r.source_hash
        FROM registro_fuente r JOIN fuente f ON f.id=r.fuente_id WHERE r.canonical_id=:id'''), {'id':tramite.id}).mappings().first()
    parametros = {'id':tramite.id,'incluir_muestra':settings.app_env != 'production'}
    hitos = db.execute(text('''SELECT h.*,f.source_type FROM hito h
        JOIN registro_fuente r ON r.canonical_id=h.canonical_id JOIN fuente f ON f.id=r.fuente_id
        WHERE h.tramite_id=:id AND r.presente AND (:incluir_muestra OR f.source_type IN ('caso_real','sistema'))
        ORDER BY nro_hito'''), parametros).mappings().all()
    documentos = db.execute(text('''SELECT d.id,d.titulo,d.estado_validacion FROM documento d
        JOIN registro_fuente r ON r.canonical_id=d.id WHERE d.tramite_id=:id AND r.presente
        AND (:incluir_muestra OR NOT d.simulado) ORDER BY d.id'''),
        parametros).mappings().all()
    ds = db.execute(text('''SELECT e.* FROM procedimiento_fuente e
        JOIN registro_fuente r ON r.canonical_id=e.canonical_id JOIN fuente f ON f.id=r.fuente_id
        WHERE e.tramite_id=:id AND r.presente AND (:incluir_muestra OR f.source_type IN ('caso_real','sistema'))'''),
        parametros).mappings().first()
    resumen = ([{'etiqueta':'Fuente del expediente', 'valor':provenance['source_file'] or provenance['source_type']}]
               if provenance else [])
    comparador = None
    if ds and (ds['monto_solicitado'] is not None or ds['monto_aprobado'] is not None):
        versiones = []
        for campo, titulo in (('monto_solicitado', 'Monto solicitado'), ('monto_aprobado', 'Monto aprobado')):
            if ds[campo] is not None:
                versiones.append({'valor':str(ds[campo]), 'titulo':titulo, 'detalle':'Cifra registrada en la fuente',
                                  'fuente':ds['canonical_id'], 'sin_documento':False})
        comparador = {'titulo':'Cifras del procedimiento', 'versiones':versiones,
                      'aviso':'Verifica los documentos antes de usar estas cifras en una decisión.',
                      'evaluacion':{'cantidad':'Por validar', 'unidad':'La fuente no acredita el impacto físico.',
                                    'monto':str(ds['monto_aprobado']) if ds['monto_aprobado'] is not None else 'Sin monto aprobado',
                                    'filas':[{'etiqueta':v['titulo'], 'valor':v['valor']} for v in versiones]}}
    plazos = None
    if ds:
        plazos = {'tarjetas':[], 'proximas':[],
                  'nota':'Plazos pendientes de validación documental y del calendario de días hábiles.'}
        if ds['fecha_limite']:
            plazos['proximas'].append({'fecha_texto':str(ds['fecha_limite']), 'titulo':'Fecha límite registrada en la fuente',
                                      'chip':{'texto':'Por validar', 'tono':'aviso'}})
    return {'tema':tramite.titulo, 'resumen': resumen,
        'linea_tiempo':[{'id':h['canonical_id'], 'fecha_texto':str(h['fecha_fin'] or h['fecha_inicio'] or 'Fecha por validar'),
                       'titulo':h['hito'],'detalle':h['descripcion'],'fuente':h['canonical_id'],
                       'chip':{'texto':'Fuente documental' if h['source_type'] in ('caso_real','sistema') else 'Dataset de muestra',
                               'tono':'aviso'},'validar':False} for h in hitos],
        'comparador':comparador,
        'impacto':None,
        'plazos':plazos,
        'documentos':[dict(d) for d in documentos]}
