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

La sesión permanece iniciada al recargar la página en la misma pestaña. Se cierra tras cinco
minutos sin actividad; cerrar la pestaña también elimina la sesión guardada en el navegador.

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
a WebP y guarda las nuevas cargas directamente en PostgreSQL, incluidas en el respaldo de la base
de datos. Las referencias a imágenes guardadas anteriormente en `PRODUCT_IMAGE_DIR` (por defecto
`data/product-images`) siguen siendo compatibles mientras esos archivos existan.

Cada usuario puede actualizar su nombre y foto desde su perfil. Las fotos se validan y
normalizan a WebP y las nuevas cargas se guardan en PostgreSQL. Las referencias a fotos
anteriores en `PROFILE_IMAGE_DIR` (por defecto `data/profile-images`) siguen siendo compatibles
mientras esos archivos existan.

Las compras pueden registrarse sin proveedor y contener varios productos. Desde **Agregar
productos** en Compras, un administrador puede registrar varios productos nuevos en una misma
compra y crear categorías al vuelo; los productos por peso mantienen el stock en kg y permiten
comprar y vender en kg o lb. El IVA del 19% es opcional por producto y se suma en la venta. Los
productos aparecen en el catálogo sin existencias hasta confirmar la recepción. Al retirar un
producto con existencias, el sistema registra una salida por el saldo restante, lo desactiva y
conserva el producto y sus movimientos para mantener las ventas y compras históricas.

## Despliegue en Streamlit Cloud, Render y Supabase

El repositorio incluye `render.yaml` para desplegar la API en Render y `requirements.txt`
para instalar la aplicación en Streamlit Community Cloud. La configuración de Render crea
un servicio Starter con un disco persistente que mantiene compatibilidad con imágenes guardadas
anteriormente en archivos; las nuevas imágenes se guardan en PostgreSQL. El disco y el servicio
pueden tener costo. Si ya existe un servicio en Render, actualice sus comandos y variables allí
en vez de crear un segundo servicio desde el Blueprint.

1. En Supabase, cree un proyecto y copie la cadena de conexión PostgreSQL (use el pooler
   de sesión si su entorno lo requiere). En Render, configure `DATABASE_URL` como
   `postgresql+psycopg://...` y añada `?sslmode=require` a la cadena. Codifique caracteres
   especiales de usuario o contraseña como URL-encoding.
2. Despliegue la API desde el repositorio en Render con `render.yaml`. El comando de
   predespliegue aplica las migraciones. `JWT_SECRET_KEY` se genera automáticamente y las
   imágenes se guardan bajo el disco persistente `/var/data`.
3. En la consola de Render, abra Shell para el servicio y ejecute
   `python -m stockflow.create_admin` una vez para crear el primer administrador.
4. En Streamlit Community Cloud, despliegue `frontend/app.py` desde este repositorio y
   configure el secreto `API_URL` con la URL pública de Render, por ejemplo:
   `https://stockflow-api-w9jx.onrender.com`. El ejemplo local está en
   `.streamlit/secrets.toml.example`; no suba `secrets.toml`.
5. Si habilita recuperación de contraseña o notificaciones, configure las variables SMTP
   en Render y `APP_BASE_URL` con la URL pública de Streamlit. Sin SMTP, esas funciones no
   pueden enviar correos.

Verifique `https://<servicio>.onrender.com/health` y `/docs` y, desde la interfaz, inicie
sesión con el administrador inicial. El endpoint de salud confirma que la API responde; no
valida por sí solo las credenciales de Supabase.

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
