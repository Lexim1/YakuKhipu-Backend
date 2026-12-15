"""Comprueba solo el entorno QA configurado; no llama a modelos de IA."""
import json
import os

import certifi
from sqlalchemy.engine import make_url


def main():
    url = make_url(os.environ["DATABASE_URL"])
    if os.environ.get("APP_ENV") != "qa" or url.database != "yakukhipu_qa":
        raise SystemExit("La validación requiere explícitamente la base independiente yakukhipu_qa.")
    # La ubicación del almacén de confianza varía entre Windows y el contenedor.
    url = url.update_query_dict({"sslmode": "verify-full", "sslrootcert": certifi.where()})
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    from app.runtime_qa import validar_entorno
    from app.validar_nube import postgres, keycloak, bucket, portal_http
    comprobaciones = [("configuracion_qa", validar_entorno), ("postgres_qa", postgres),
                      ("acceso_oidc_qa", keycloak), ("bucket_privado_qa", bucket),
                      ("portal_y_permisos_sin_sesion", portal_http)]
    correcto = True
    for nombre, funcion in comprobaciones:
        try:
            funcion()
        except Exception as exc:
            correcto = False
            print(json.dumps({"servicio": nombre, "estado": "fallo", "tipo": type(exc).__name__}), flush=True)
        else:
            print(json.dumps({"servicio": nombre, "estado": "ok"}), flush=True)
    return 0 if correcto else 1


if __name__ == "__main__":
    raise SystemExit(main())
