# Flujo de cambios

Cada tarea se desarrolla en una rama nueva desde qa y se entrega por PR hacia qa. Tras CI, revisión, despliegue, pruebas funcionales y aprobación del entorno qa-aprobado, se propone un PR qa → master. No publicar directamente en las ramas base ni llevar una feature a producción sin el candidato integrado y probado.

Responsables acordadas: Lexim1, vAlp092 y CoffeLexus. La cuenta que inicia el run no puede aprobarlo. Lexim1 y CoffeLexus pertenecen a Alexia: mantener revisión independiente entre Alexia y Aracelly.

Producción usa Railway/master. QA usa Render/qa, Neon y bucket propios. Portal y worker se ejecutan juntos solo en el servicio gratuito de QA. La separación de repositorios no cambia por sí sola el despliegue.

Ver [operación, protecciones y activación](docs/flujo_qa_produccion.md). Tener estos archivos en una propuesta no demuestra que las reglas externas estén activas.

No versionar .env, contraseñas, claves, sesiones ni exportaciones de la base operativa. No ejecutar migraciones ni modificar datos de producción desde los workflows de QA. Revisar y probar las migraciones sobre QA antes de cualquier ejecución deliberada en producción.
