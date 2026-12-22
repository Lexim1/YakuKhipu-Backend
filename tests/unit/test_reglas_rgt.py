from datetime import date,timedelta
from app.modules.reglas_rgt import POR_ID,metas,vigente
from app.modules.reloj import contar


def test_fuentes_y_naturalezas_del_expediente():
    assert POR_ID['rgt-cpi-total']['dias']==POR_ID['rgt-ufi-total']['dias']==30
    assert [POR_ID[k]['dias'] for k in ('rgt-rp-inicio','rgt-rp-evaluacion','rgt-rp-difusion-2025','rgt-rp-aprobacion-2025')]==[30,60,45,60]
    assert POR_ID['rgt-rp-evaluacion-consulta']['dias']==120
    assert POR_ID['rgt-rp-evaluacion-consulta']['condicion']
    assert all(m['naturaleza']=='gestion' for m in metas('CPI'))
    assert [m['dias'] for m in metas('CPI')]==[1,2,10,24,5]
    assert POR_ID['rgt-rp-comentarios-2025']['dias']==15
    assert not vigente(POR_ID['rgt-rp-comentarios-2025'],date(2024,1,1))


def test_calendario_no_excluye_fines_de_semana():
    usados,fecha=contar(date(2026,1,2),date(2026,1,12),10,{},unidad='calendario')
    assert usados==10 and fecha==date(2026,1,12)


def test_feriado_cambio_anio_y_suspension_documentada():
    inicio=date(2026,12,30)
    calendario={inicio+timedelta(days=n):(inicio+timedelta(days=n)).weekday()<5 for n in range(1,15)}
    calendario[date(2027,1,1)]=False
    usados,fecha=contar(inicio,date(2027,1,6),3,calendario,[(date(2027,1,4),date(2027,1,4))])
    assert fecha==date(2027,1,6) and usados==3
