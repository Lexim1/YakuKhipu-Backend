"""Validación de la evidencia de respuesta, sin confirmar la transacción."""
from ..core.errores import DatosInvalidos


def verificar_evidencia(pendiente, informado, datos, fecha):
    """El llamador conserva permisos, bloqueo, historial y commit atómico."""
    documento_id = datos.get('documento_id') or pendiente.documento_id
    if documento_id == informado.get('requerimiento_documento_id'):
        raise DatosInvalidos('Selecciona el documento de respuesta de la EPS, no el oficio del requerimiento.')
    if pendiente.fecha_acreditada and fecha < pendiente.fecha_acreditada:
        raise DatosInvalidos('La verificación no puede ser anterior a la presentación informada por la EPS.')
    if not pendiente.documento_id:
        pendiente.documento_id = datos['documento_id']
    pendiente.verificada = True
