"""Reglas transcritas del RGT y metas del expediente D3; no decide expedientes."""
from datetime import date

RGT = 'https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd'
MOD = 'https://busquedas.elperuano.pe/dispositivo/NL/2451940-1'
COMP = 'https://cdn.www.gob.pe/uploads/document/file/4388328/Compendio%20del%20Reglamento%20General%20de%20Tarifas%20de%20los%20Servicios%20de%20Saneamiento%20brindados%20por%20Empresas%20Prestadoras.pdf'


def regla(id, procedimiento, etapa, evento, dias, articulo, desde='2021-07-28', fuente=RGT,
          calendario='habiles', condicion=None, hasta=None, limite='maximo'):
    return dict(id=id, procedimiento=procedimiento, etapa=etapa, evento_inicial=evento,
                dias=dias, articulo=articulo, vigente_desde=desde, vigente_hasta=hasta,
                fuente=fuente+' · '+articulo, calendario=calendario, condicion=condicion,
                naturaleza='normativo', limite=limite)


REGLAS = [
    regla('rgt-ufi-total','UFI',None,'ingreso',30,'89.7'),
    regla('rgt-cpi-total','CPI',None,'ingreso',30,'93.8'),
    regla('rgt-ufi-informacion','UFI','informacion','notificacion',10,'89.6',limite='hasta'),
    regla('rgt-cpi-informacion','CPI','informacion','notificacion',10,'93.7',limite='hasta'),
    regla('rgt-rp-inicio','RP','inicio','ingreso',30,'45.1'),
    regla('rgt-rp-observaciones','RP','observaciones','ingreso',10,'45.2'),
    regla('rgt-rp-subsanacion','RP','subsanacion','notificacion',10,'45.2',limite='hasta'),
    regla('rgt-rp-evaluacion','RP','evaluacion','resolucion_inicio',60,'46.3'),
    regla('rgt-rp-evaluacion-consulta','RP','evaluacion','resolucion_inicio',120,'46.4 y 44.2',
          desde='2022-05-17',fuente=COMP,condicion='Inicio de oficio sin informe de consulta pública; aplicación del art. 44.2'),
    regla('rgt-rp-difusion-2025','RP','difusion','publicacion_difusion',45,'47.5',desde='2025-10-27',fuente=MOD),
    regla('rgt-rp-audiencia-2025','RP','audiencia','publicacion_difusion',30,'47.2',desde='2025-10-27',fuente=MOD),
    regla('rgt-rp-comentarios-2025','RP','comentarios','audiencia',15,'47.4',desde='2025-10-27',fuente=MOD),
    regla('rgt-rp-convocatoria-2025','RP','convocatoria','publicacion_convocatoria',10,'48.2',desde='2025-10-27',fuente=MOD,
          calendario='calendario',limite='minimo'),
    regla('rgt-rp-aprobacion-2025','RP','aprobacion','termino_difusion',60,'49.3',desde='2025-10-27',fuente=MOD),
]
POR_ID = {r['id']:r for r in REGLAS}


def metas(procedimiento):
    """Las imágenes de las páginas 9–11 son metas internas propuestas."""
    datos = {'UFI': [('derivacion',1),('subsanacion',2),('informacion',10),('evaluacion',24),('firma_decision',5)],
             'CPI': [('derivacion',1),('subsanacion',2),('informacion',10),('evaluacion',24),('firma_decision',5)],
             'RP': [('derivacion',1),('revision_inicial',7),('decision_inicio',17),('evaluacion',50),
                    ('decision_difusion',10),('informe_final',50),('decision_final',10)]}
    pagina = {'UFI':9,'RP':10,'CPI':11}.get(procedimiento)
    return [dict(etapa=e,dias=d,calendario='habiles',naturaleza='gestion',
                 fuente=f'Expediente General del Desafío 3, v1.0 noviembre 2026, página {pagina}',
                 nota='Meta propuesta de gestión; no sustituye el límite normativo ni el oficio individual.')
            for e,d in datos.get(procedimiento, [])]


def catalogo(procedimiento):
    return [r for r in REGLAS if r['procedimiento']==procedimiento]+metas(procedimiento)


def vigente(r, fecha):
    return date.fromisoformat(r['vigente_desde']) <= fecha and (
        not r['vigente_hasta'] or fecha <= date.fromisoformat(r['vigente_hasta']))
