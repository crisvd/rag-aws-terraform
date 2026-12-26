# rag-aws-terraform

**Terraform que despliega en AWS el RAG de [`rag-hibrido-pgvector`](https://github.com/crisvd/rag-hibrido-pgvector) con IAM de mínimo privilegio, red totalmente privada y alertas de presupuesto, y que se verifica con 19 reglas de política cuya capacidad de fallar está demostrada una por una.** Nada se aplicó en una cuenta real de AWS.

## Qué construye (69 recursos en el plan)

* **Red:** una VPC **sin internet gateway, sin NAT y sin subredes públicas**. Dos subredes privadas, un grupo de seguridad por capa (cada regla es un recurso con nombre), grupo por defecto cerrado, flow logs. Los servicios de AWS se alcanzan por *VPC endpoints*.
* **IAM:** dos cargas (la API y una tarea de ingesta), cada una con su propio rol de ejecución (solo *sus* secretos, solo *su* grupo de logs, solo *este* repositorio) y un rol de tarea **sin permisos**, porque el RAG solo habla con PostgreSQL.
* **Datos:** RDS PostgreSQL 16 cifrado con una clave KMS propia, no público, TLS obligatorio, respaldos, protección contra borrado, y la contraseña maestra la crea y administra RDS, así que **ninguna contraseña entra al estado de Terraform**. Los secretos de la aplicación se crean **vacíos** y se llenan a mano una vez.
* **Presupuesto y alarmas:** presupuesto mensual con alertas reales al 50/80/100 % y una alerta de **pronóstico** al 100 %, más alarmas de CloudWatch (5xx, destinos no saludables, CPU de la API y de la base, poco espacio).
* **Costo estimado:** un script que lee los recursos del plan y los valora con precios públicos de AWS, incluidas las alternativas.

## Cómo se verificó (sin cuenta, sin costo)

| Verificación | Resultado |
|---|---|
| `fmt`, `validate` | pasan |
| `plan` sin conexión (credenciales falsas) | **69 por crear** |
| **19 reglas de política** sobre el JSON del plan | 19/19 pasan |
| **62 pruebas de mutación**: se inyecta la violación y la regla debe detectarla | 62/62 detectadas |
| **checkov** (segunda opinión) | código: 247 pasan, **14 fallan** (11 distintos); plan: 197 pasan, 11 fallan. Todos listados, ninguno suprimido |

Una regla que no puede leer lo que necesita **falla**, no pasa. Los hallazgos de checkov están en `policy/checkov_accepted.json`, cada uno con su razón: los abiertos son la rotación automática de secretos, la base en una sola AZ por defecto y la retención de logs de 30 días. El CI falla si aparece uno nuevo.

## Costo (estimación, no factura)

Unos **116 USD/mes** con los valores por defecto (us-east-1, precios de lista, leídos de la API pública de precios el 2026-12-25). Lo interesante: cuatro endpoints en dos zonas cuestan 58,50 USD, **más que un NAT gateway** (33,30). Los endpoints son una decisión de **seguridad** (las tareas no tienen ruta a internet), no un ahorro. Tabla completa y supuestos en `docs/COST.md`.

## Lo que esto NO demuestra

* **Nunca se aplicó.** `plan` valida contra el esquema del proveedor, no que AWS acepte todo ni que funcione en ejecución. No verifiqué, por ejemplo, que `pgvector` esté disponible en la versión de PostgreSQL elegida.
* **La imagen del RAG nunca ha corrido en esta pila, y es la mayor brecha.** Desde el commit `74cf4aa` de `rag-hibrido-pgvector` ese repositorio tiene Dockerfile (520 MB, usuario no root uid 10001) y una dirección de escucha configurable (`RAGH_HOST`; la imagen usa `0.0.0.0`; fuera de un contenedor sigue siendo `127.0.0.1`). Leído contra esta configuración: el puerto 8000 y la ruta `/health` coinciden con el grupo de destino, los nombres `RAGH_*` coinciden, y como un `command` de ECS reemplaza el `CMD` de la imagen pero no su `ENV`, el `api_command` por defecto ahora escucha en `0.0.0.0`. **Comparé los textos; no volví a planificar ni validar esta pila contra la imagen, y no corrí la imagen en AWS.** Lo que aún fallaría o requiere cambio (ver DECISIONS 15): la imagen **no** trae el modelo de embeddings (lo descarga en el primer `/ask` a `/models`) y estas tareas no tienen internet, usan `HF_HUB_OFFLINE=1`, sistema de archivos raíz de solo lectura y solo `/tmp` escribible; además hay que construirla `linux/arm64` (la probada se construyó en x86).
* **El script del esquema** del RAG trae contraseñas de desarrollo fijas: un despliegue real debe ejecutar una copia editada.
* **El costo es aritmética** sobre precios de lista y un uso supuesto, para una región. Budgets y el correo de SNS se valoraron en 0 según la documentación de AWS, no según la API de precios.
* **19 reglas no son una revisión de seguridad.** Sin WAF, GuardDuty/Config/CloudTrail, VPN ni DNS para los clientes. El estado de Terraform es local, sin backend remoto.
* Una cuenta, una región, un ambiente.

## Cómo correr las verificaciones

```bash
python scripts/refresh_fixture.py
python -m unittest discover -s tests -t .
python policy/rules.py tests/fixtures/plan.json
python scripts/checkov_gate.py
python cost/estimate.py tests/fixtures/plan.json
```

**Nunca ejecuté `terraform apply`, y `offline.tfvars` (valores falsos) no debe usarse con él.**
