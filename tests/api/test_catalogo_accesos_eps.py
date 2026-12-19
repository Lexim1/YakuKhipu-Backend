from test_api_actores import entorno, entrar
from app.models import Eps, Usuario


def test_catalogo_cuenta_usuarios_activos_por_eps_sin_exponer_identidades(entorno):
    e = entorno
    e.db.add(Eps(id='sin-acceso', nombre='EPS sin acceso', simulado=False))
    e.db.add(Usuario(id='inactivo', nombre_visible='Cuenta desactivada', perfil='eps',
                     eps_id='sin-acceso', activo=False, rol_id='eps', credenciales_version=1))
    e.db.add(Usuario(id='interno', nombre_visible='Personal SUNASS', perfil='sunass',
                     eps_id='sin-acceso', activo=True, rol_id='jefatura_dre', credenciales_version=1))
    entrar(e)
    respuesta = e.client.get('/api/recepcion/catalogos')
    assert respuesta.status_code == 200, respuesta.text
    empresas = {x['id']: x for x in respuesta.json()['empresas']}
    assert empresas['eps-a']['usuarios_activos'] == 1
    assert empresas['eps-b']['usuarios_activos'] == 1
    assert empresas['sin-acceso']['usuarios_activos'] == 0
    assert set(empresas['sin-acceso']) == {'id', 'nombre', 'usuarios_activos'}
    assert 'Cuenta desactivada' not in respuesta.text


def test_eps_no_puede_consultar_el_catalogo_institucional(entorno):
    entrar(entorno, 'empresa-a')
    assert entorno.client.get('/api/recepcion/catalogos').status_code == 403
