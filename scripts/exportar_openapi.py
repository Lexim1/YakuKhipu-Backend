"""Exporta el contrato frontend sin conectar a BD ni llamar a un proveedor IA."""
import json
import argparse
from pathlib import Path
from app.main import app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verificar sin sobrescribir el contrato')
    args = parser.parse_args()
    path=Path(__file__).resolve().parents[1]/'docs'/'openapi.json'
    schema = app.openapi()
    if args.check:
        if not path.exists() or json.loads(path.read_text(encoding='utf-8')) != schema:
            raise SystemExit('Contrato desactualizado: ejecutar python -m scripts.exportar_openapi y revisar el cambio.')
        print('Contrato vigente; sin conexiones a BD o IA.')
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(schema,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'Contrato exportado: {len(app.openapi()["paths"])} rutas')


if __name__=='__main__': main()
