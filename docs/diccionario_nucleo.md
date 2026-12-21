# Diccionario del núcleo

Extraído del instalador PostgreSQL aislado. No acredita por sí solo el catálogo desplegado ni 3FN.

## eps

| Columna | Tipo | Nulo | Default / identidad |
|---|---|---|---|
| id | VARCHAR(80) | False |  |
| nombre | TEXT | False |  |
| region | TEXT | True |  |
| tamano | TEXT | True |  |
| simulado | BOOLEAN | False | false |

PK: ['id']

- FK eps_id_fkey: ['id'] → registro_fuente['canonical_id']

## usuario

| Columna | Tipo | Nulo | Default / identidad |
|---|---|---|---|
| id | VARCHAR(80) | False |  |
| nombre_visible | TEXT | False |  |
| perfil | TEXT | False |  |
| eps_id | VARCHAR(80) | True |  |
| activo | BOOLEAN | False | true |
| rol_id | VARCHAR(30) | False |  |
| credenciales_version | INTEGER | False | 1 |
| creado | TIMESTAMP | False | now() |

PK: ['id']

- FK usuario_eps_id_fkey: ['eps_id'] → eps['id']
- FK usuario_rol_perfil_fk: ['rol_id', 'perfil'] → rol['id', 'perfil']
- CHECK perfil = 'eps'::text AND eps_id IS NOT NULL OR perfil = 'sunass'::text AND eps_id IS NULL
- CHECK credenciales_version > 0
- CHECK perfil = ANY (ARRAY['sunass'::text, 'eps'::text])

## tramite

| Columna | Tipo | Nulo | Default / identidad |
|---|---|---|---|
| id | VARCHAR(80) | False |  |
| procedimiento | TEXT | False |  |
| eps_id | VARCHAR(80) | False |  |
| titulo | TEXT | False |  |
| estado | TEXT | False |  |
| paso_actual | INTEGER | False | 1 |
| etapa | TEXT | False |  |
| responsable | TEXT | True |  |
| fecha_inicio | DATE | True |  |
| fecha_inicio_etapa | DATE | True |  |
| fecha_fin | DATE | True |  |
| publicable | BOOLEAN | False | false |
| simulado | BOOLEAN | False | false |
| version | INTEGER | False | 1 |
| huella_fuentes | TEXT | False | ''::text |
| presentacion | JSON | True |  |
| ficha_eps | JSON | True |  |
| ficha_agente | JSON | True |  |
| actualizado | TIMESTAMP | False | now() |

PK: ['id']

- FK tramite_eps_id_fkey: ['eps_id'] → eps['id']
- FK tramite_id_fkey: ['id'] → registro_fuente['canonical_id']
- UNIQUE ['id', 'eps_id']
- CHECK fecha_fin IS NULL OR fecha_inicio IS NULL OR fecha_fin >= fecha_inicio
- CHECK estado = ANY (ARRAY['en_evaluacion'::text, 'requiere_respuesta'::text, 'requiere_subsanacion'::text, 'en_consulta'::text, 'autorizado'::text, 'no_autorizado'::text, 'concluido'::text])
- CHECK paso_actual > 0
- Índice tramite_eps: ['eps_id']; único=False; {'postgresql_include': []}
- Índice tramite_id_eps_id_key: ['id', 'eps_id']; único=True; {'postgresql_include': []}

## documento

| Columna | Tipo | Nulo | Default / identidad |
|---|---|---|---|
| id | VARCHAR(120) | False |  |
| tramite_id | VARCHAR(80) | False |  |
| titulo | TEXT | False |  |
| referencia | TEXT | True |  |
| visibilidad | TEXT | False | 'interna'::text |
| estado_validacion | TEXT | False | 'por_validar'::text |
| archivo | TEXT | True |  |
| paginas | INTEGER | True |  |
| simulado | BOOLEAN | False | false |

PK: ['id']

- FK documento_id_fkey: ['id'] → registro_fuente['canonical_id']
- FK documento_tramite_id_fkey: ['tramite_id'] → tramite['id']
- UNIQUE ['id', 'tramite_id']
- CHECK paginas > 0
- CHECK visibilidad = ANY (ARRAY['interna'::text, 'partes'::text, 'publica'::text])
- Índice documento_id_tramite_id_key: ['id', 'tramite_id']; único=True; {'postgresql_include': []}
- Índice documento_tramite: ['tramite_id']; único=False; {'postgresql_include': []}

## fragmento

| Columna | Tipo | Nulo | Default / identidad |
|---|---|---|---|
| id | VARCHAR(140) | False |  |
| documento_id | VARCHAR(120) | False |  |
| tramite_id | VARCHAR(80) | False |  |
| pagina_pdf | INTEGER | False |  |
| pagina_impresa | TEXT | True |  |
| texto | TEXT | False |  |
| requiere_ocr | BOOLEAN | False | false |
| metadatos | JSON | True |  |

PK: ['id']

- FK fragmento_documento_id_tramite_id_fkey: ['documento_id', 'tramite_id'] → documento['id', 'tramite_id']
- UNIQUE ['documento_id', 'pagina_pdf']
- CHECK pagina_pdf > 0
- Índice fragmento_documento_id_pagina_pdf_key: ['documento_id', 'pagina_pdf']; único=True; {'postgresql_include': []}
- Índice fragmento_tramite: ['tramite_id']; único=False; {'postgresql_include': []}

## actuacion

| Columna | Tipo | Nulo | Default / identidad |
|---|---|---|---|
| id | BIGINT | False | {'always': False, 'start': 1, 'increment': 1, 'minvalue': 1, 'maxvalue': 9223372036854775807, 'cache': 1, 'cycle': False} |
| tramite_id | VARCHAR(80) | False |  |
| tipo | TEXT | False |  |
| titulo | TEXT | False |  |
| detalle | TEXT | True |  |
| fecha_acreditada | DATE | True |  |
| fecha_por_validar | BOOLEAN | False | false |
| actor | TEXT | True |  |
| documento_id | VARCHAR(120) | True |  |
| fuente | TEXT | True |  |
| usuario_id | VARCHAR(80) | True |  |
| estado_origen | TEXT | False |  |
| estado_destino | TEXT | False |  |
| paso_origen | INTEGER | False |  |
| paso_destino | INTEGER | False |  |
| verificada | BOOLEAN | False | true |
| clave_idempotencia | TEXT | True |  |
| peticion_hash | VARCHAR(64) | True |  |
| registrado | TIMESTAMP | False | now() |
| interviniente_id | TEXT | True |  |

PK: ['id']

- FK actuacion_documento_id_tramite_id_fkey: ['documento_id', 'tramite_id'] → documento['id', 'tramite_id']
- FK actuacion_interviniente_id_fkey: ['interviniente_id'] → interviniente_documental['id']
- FK actuacion_tramite_id_fkey: ['tramite_id'] → tramite['id']
- FK actuacion_usuario_id_fkey: ['usuario_id'] → usuario['id']
- UNIQUE ['tramite_id', 'clave_idempotencia']
- Índice actuacion_tramite: ['tramite_id', 'id']; único=False; {'postgresql_include': []}
- Índice actuacion_tramite_id_clave_idempotencia_key: ['tramite_id', 'clave_idempotencia']; único=True; {'postgresql_include': []}

## asignacion_tramite

| Columna | Tipo | Nulo | Default / identidad |
|---|---|---|---|
| id | BIGINT | False | {'always': True, 'start': 1, 'increment': 1, 'minvalue': 1, 'maxvalue': 9223372036854775807, 'cache': 1, 'cycle': False} |
| tramite_id | VARCHAR(80) | False |  |
| usuario_id | VARCHAR(80) | False |  |
| asignado_por | VARCHAR(80) | False |  |
| inicio | TIMESTAMP | False | now() |
| fin | TIMESTAMP | True |  |
| motivo | TEXT | True |  |

PK: ['id']

- FK asignacion_tramite_asignado_por_fkey: ['asignado_por'] → usuario['id']
- FK asignacion_tramite_tramite_id_fkey: ['tramite_id'] → tramite['id']
- FK asignacion_tramite_usuario_id_fkey: ['usuario_id'] → usuario['id']
- CHECK fin IS NULL OR fin >= inicio
- Índice asignacion_activa_unica: ['tramite_id']; único=True; {'postgresql_where': '(fin IS NULL)', 'postgresql_include': []}
- Índice asignacion_usuario: ['usuario_id', 'tramite_id']; único=False; {'postgresql_where': '(fin IS NULL)', 'postgresql_include': []}
