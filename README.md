# STOCKFLOW

Aplicación administrativa de inventario construida con FastAPI, Streamlit, SQLAlchemy 2,
PostgreSQL, Alembic y `uv`. Streamlit consume exclusivamente la API; las validaciones,
permisos y transacciones de negocio viven en FastAPI.

## Requisitos

- Python 3.11 o superior
- `uv`
- PostgreSQL 14 o superior

## Puesta en marcha

1. Copie `.env.example` a `.env`, configure una clave JWT aleatoria y cambie la contraseña
   de PostgreSQL. Puede iniciar PostgreSQL con `docker compose up -d postgres`.
2. Instale dependencias: `uv sync`.
3. Aplique las migraciones: `uv run alembic upgrade head`.
4. Cree el administrador inicial de forma segura: `uv run python -m stockflow.create_admin`.
   El comando solicita la contraseña de forma interactiva; nunca existe un alta pública de
   cuentas administrativas.
5. Inicie la API: `uv run uvicorn stockflow.main:app --app-dir backend --reload`.
6. En otra terminal, inicie Streamlit: `uv run streamlit run frontend/app.py`.

## Inicio rápido en Windows

Ejecute `.\start-stockflow.ps1` desde PowerShell. El script aplica las migraciones pendientes,
inicia la API y Streamlit, verifica que ambos respondan y abre la aplicación en el navegador.
La base local persistente es `stockflow-preview.db`; no requiere PostgreSQL ni Docker.
La API usa `http://127.0.0.1:8001` y Streamlit usa `http://127.0.0.1:8501`.

La API interactiva queda disponible en `/docs`. Configure `API_URL` para conectar la interfaz.
Las cuentas nuevas solo pueden solicitar acceso y permanecen pendientes hasta la aprobación
de un administrador total. Hay dos roles: **Administrador total** y **Empleado**. El rol
Empleado conserva los permisos operativos del antiguo usuario regular. Los empleados aprobados
pueden consultar la información operativa
y registrar ventas, clientes y compras pendientes. Solo un administrador total puede crear o
editar productos, modificar existencias, administrar proveedores y categorías, recibir compras,
anular ventas, cambiar datos de clientes, gestionar cuentas, cambiar la configuración y consultar
o exportar reportes financieros.

## Recuperación de contraseña

Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` y `SMTP_FROM_EMAIL` en
`.env` para habilitar el envío de enlaces de recuperación. `SMTP_STARTTLS` activa TLS (por
defecto, recomendado para el puerto 587), `APP_BASE_URL` debe apuntar a la dirección de
Streamlit y `PASSWORD_RESET_EXPIRE_MINUTES` define la vigencia del enlace.
`PASSWORD_RESET_COOLDOWN_SECONDS` limita solicitudes repetidas por cuenta. Use credenciales de
aplicación del proveedor de correo y no comparta ni suba `.env`.

Los formularios muestran con `*` los campos obligatorios. Las solicitudes nuevas aparecen en la
campanita del administrador y se actualizan cada cinco segundos mientras la aplicación está abierta.

Después de actualizar el código, aplique la migración con `uv run alembic upgrade head`. En la
pantalla de acceso, el usuario puede seleccionar **Olvidé contraseña**; el enlace recibido abre
el formulario para definir una contraseña nueva. Los tokens vencen, se almacenan como hash y
solo pueden utilizarse una vez.

## Configuración

Un administrador total puede editar el perfil del negocio, definir el umbral general de alertas
de stock y configurar notificaciones de solicitudes y existencias bajas. Los avisos requieren
SMTP configurado en el entorno de la API. Las credenciales SMTP y la clave JWT no se guardan en
el perfil ni se muestran en la interfaz.

La sección **Respaldos** descarga una exportación JSON de las tablas de la aplicación. El archivo
incluye datos personales y hashes de credenciales; almacénelo de forma protegida. La interfaz no
restaura respaldos. Aplique las migraciones antes de iniciar la versión nueva:
`uv run alembic upgrade head`.

Las imágenes de productos aceptan JPG, PNG y WebP de hasta 5 MB. La API las valida, las normaliza
a WebP y las guarda en `PRODUCT_IMAGE_DIR` (por defecto `data/product-images`). Esta carpeta debe
persistir entre despliegues y respaldarse aparte del respaldo JSON. Si la API corre en un
contenedor, monte un volumen persistente en esa ruta.

Cada usuario puede actualizar su nombre y foto desde su perfil. Las fotos se validan y
normalizan a WebP y se guardan por separado en `data/profile-images`; monte y respalde también
esta carpeta de forma persistente para conservarlas entre reinicios y despliegues.

## Arquitectura

- `backend/stockflow`: API, autenticación, modelos, esquemas, reglas y acceso a datos.
- `frontend/app.py`: interfaz Streamlit y cliente HTTP de la API.
- `alembic`: historial de migraciones.
- `tests`: pruebas de reglas de negocio y endpoints.

Las ventas confirmadas bloquean filas de producto, comprueban existencias y registran salidas
dentro de una única transacción. El campo `Idempotency-Key` hace segura la repetición de una
solicitud. Las compras solo ingresan inventario al confirmar su recepción. Los movimientos son
inmutables; las operaciones compensatorias conservan el historial.

## Rentabilidad

La utilidad estimada se calcula como ventas confirmadas menos costo registrado de los productos
vendidos y gastos registrados en el período. No incluye impuestos ni costos indirectos que no
hayan sido ingresados. Las ventas anuladas no se consideran ingresos.
