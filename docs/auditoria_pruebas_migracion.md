# Auditoría de las pruebas de migración

## Veredicto sobre la prueba anterior (commit 09366c0)

La ejecución correcta era real, pero su cobertura era insuficiente para acreditar
una actualización completa. Se corrige el alcance de la evidencia anterior.

| Hallazgo | Riesgo para la aceptación | Corrección |
|---|---|---|
| Origen construido quitando dos includes del candidato | Una modificación del instalador podía alterar también la supuesta versión anterior | Instalador e includes extraídos del commit histórico fijo 0d6f7e6 |
| Huella únicamente de tramite | Podía pasar aunque cambiara una suspensión, documento, recepción o historial | Cantidad y huella de todas las columnas anteriores en todas las tablas public/seguridad; secuencias incluidas |
| Sin suspensiones/prórrogas previas controladas | El backfill podía no ejecutarse sobre ninguna fila relevante | Fixtures previas de dos EPS, plazo, suspensión, prórroga, propuesta y recepción |
| Reaplicación fallaba en la primera sentencia | No demostraba rollback de cambios ya realizados dentro de la transacción | Inconsistencias previas en propuesta, suspensión, prórroga y recepción; comparación de esquema, ACL y filas después del fallo |
| Cualquier salida no cero se aceptaba como reaplicación rechazada | Un error de conexión podía pasar como resultado correcto | Comprobación de SQLSTATE 42710 y nombre de la restricción |
| Sin conflicto de bloqueos | No acreditaba lock_timeout ni ausencia de DDL parcial | Bloqueo ACCESS EXCLUSIVE; espera de SQLSTATE 55P03 y comparación completa |
| assert en una herramienta ejecutable | python -O desactivaba la mayoría de verificaciones | Comprobaciones explícitas que lanzan RuntimeError |
| Restauración del esquema ya nuevo y solo cinco tablas de recorridos | No demostraba recuperación del estado anterior a migrar | Dump del estado anterior y restauración en otra base; datos, secuencias, esquema y ACL comparados |

Las pruebas de integración positivas/negativas sobre el instalador nuevo sí eran
útiles. La carencia estaba en extrapolarlas a una actualización con datos previos.
Una suite verde no garantiza escenarios que no contiene.

## Prueba reforzada

`scripts/probar_actualizacion_aislada.py` exige un clúster local desechable con
PGHOST loopback, sin PGSERVICE y sin PGHOSTADDR externo. Genera nombres de bases
únicos y no borra ni sobrescribe bases existentes. Requiere los roles globales de
la instalación inicial de CI; reutilizarlos no acredita creación/rotación de LOGIN.

Parte del instalador y includes del commit
`0d6f7e6347698ea7da9e308526fffa2b1415d6e2`. La única adaptación del DDL histórico
es el nombre de la base y omitir la recreación del rol global del worker ya
presente en ese clúster. Se conserva la huella del instalador y el commit fuente.

Comprueba:

1. Preservación de todas las filas y columnas anteriores, incluidas JSON y seguridad.
2. Equivalencia de esquema y ACL con la instalación nueva candidata.
3. Backfill del trámite de suspensión/prórroga y EPS generada de la recepción.
4. FK validadas y rechazo de escrituras cruzadas con la restricción esperada.
5. Compatibilidad con INSERT/UPDATE anteriores que omiten tramite_id.
6. Retirada efectiva de DELETE sin retirar SELECT/INSERT/UPDATE.
7. Reaplicación de integridad rechazada sin cambios; permisos idempotentes.
8. Rollback íntegro ante cuatro inconsistencias preexistentes en distintas etapas.
9. Rollback íntegro al agotar lock_timeout por una tabla bloqueada.
10. Recuperación en otra base del estado anterior, con esquema, ACL y secuencias.

Los casos de error se ejecutan en clones separados del estado histórico. El
respaldo recuperado no se utiliza para sobrescribir la base migrada.
La migración de reglas RGT inserta 14 IDs nuevos previstos. Se comprueba que no
existían en el origen y se verifican por separado; no se excluye ninguna fila
anterior de la comparación ni se permite que otras tablas crezcan silenciosamente.

## Ejecución y límites

Después de instalar el candidato en el clúster efímero:

```sh
PGHOST=127.0.0.1 PGUSER=postgres python -O -m scripts.probar_actualizacion_aislada
```

En Windows puede fijarse PSQL a la ruta absoluta de psql.exe; pg_dump y pg_restore
se buscan a su lado. CI obtiene el historial con fetch-depth: 0 y conserva el
informe JSON como artefacto `auditoria-migraciones`. La ausencia del commit histórico
produce error; no existe sustitución silenciosa por el instalador actual.

Esta prueba usa datos del instalador y fixtures aisladas. No es un ensayo con una
copia de producción ni un benchmark del tiempo de bloqueo en Neon. No prueba la
configuración TLS/red, los binarios del bucket, ni recuperación de escrituras
posteriores al respaldo. Esas comprobaciones requieren evidencia independiente.
La huella del esquema excluye propietarios y las ACL se comparan para las
relaciones de public/seguridad (tablas, vistas, secuencias e índices). No se presenta
como verificación de roles globales, contraseñas, permisos CONNECT del destino,
propiedad ni todos los privilegios de funciones/esquemas de una restauración externa.

PostgreSQL puede representar una conversión de ARRAY de literales varchar a
text[] como conversiones individuales a text tras pg_restore. Se normaliza solo
esa equivalencia de tipos incorporados. Cambios de valores, CHECK o expresiones
distintas siguen produciendo diferencias, comprobadas por pruebas unitarias.
