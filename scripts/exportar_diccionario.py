"""Exporta metadatos, nunca filas operativas ni la URL de conexión."""
import os
from pathlib import Path
from sqlalchemy import create_engine, inspect

TABLAS = ('eps', 'usuario', 'tramite', 'documento', 'fragmento', 'actuacion', 'asignacion_tramite')


def main():
    engine = create_engine(os.environ['VERIFY_DATABASE_URL'])
    inspector = inspect(engine)
    lines = ['# Diccionario del núcleo', '',
             'Extraído del instalador PostgreSQL aislado. No acredita por sí solo el catálogo desplegado ni 3FN.', '']
    for tabla in TABLAS:
        lines.extend([f'## {tabla}', '', '| Columna | Tipo | Nulo | Default / identidad |', '|---|---|---|---|'])
        for c in inspector.get_columns(tabla):
            default = c.get('default') or (str(c['identity']) if c.get('identity') else '')
            lines.append(f"| {c['name']} | {c['type']} | {c['nullable']} | {default} |")
        lines.extend(['', 'PK: '+str(inspector.get_pk_constraint(tabla)['constrained_columns']), ''])
        for fk in inspector.get_foreign_keys(tabla):
            lines.append(f"- FK {fk['name']}: {fk['constrained_columns']} → {fk['referred_table']}{fk['referred_columns']}")
        for unique in inspector.get_unique_constraints(tabla):
            lines.append(f"- UNIQUE {unique['column_names']}")
        for check in inspector.get_check_constraints(tabla):
            lines.append(f"- CHECK {check['sqltext']}")
        for index in inspector.get_indexes(tabla):
            lines.append(f"- Índice {index['name']}: {index['column_names']}; único={index['unique']}; {index.get('dialect_options', {})}")
        lines.append('')
    Path('docs/diccionario_nucleo.md').write_text('\n'.join(lines), encoding='utf-8')
    engine.dispose()


if __name__ == '__main__':
    main()
