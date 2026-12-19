import hashlib
import io
import json
import logging
import secrets
import smtplib
import warnings
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from PIL import Image, UnidentifiedImageError
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from stockflow.config import settings
from stockflow.database import Base, get_db
from stockflow.models import (
    AppSettings,
    AuditLog,
    AuthSession,
    Category,
    Customer,
    Expense,
    InventoryMovement,
    Product,
    Purchase,
    PurchaseItem,
    PurchaseReceipt,
    Sale,
    SaleItem,
    SalesOrder,
    SalesOrderItem,
    Supplier,
    User,
)
from stockflow.password_reset_mail import send_password_reset_email
from stockflow.schemas import (
    ApprovalIn,
    AppSettingsIn,
    CategoryIn,
    CustomerIn,
    ExpenseIn,
    LoginInput,
    MovementIn,
    OrderIn,
    PasswordResetConfirm,
    PasswordResetRequest,
    ProductIn,
    ProfileUpdate,
    PurchaseIn,
    ReceiptIn,
    RegisterInput,
    SaleIn,
    SupplierIn,
    TokenOut,
    UserOut,
)
from stockflow.security import (
    SESSION_IDLE_TIMEOUT_MINUTES,
    create_access_token,
    get_current_user,
    hash_password,
    require_admin,
    verify_password,
)

app = FastAPI(title="STOCKFLOW API", version="0.1.0")
logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAX_PRODUCT_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PRODUCT_IMAGE_PIXELS = 25_000_000
PRODUCT_IMAGE_SIZE = (1600, 1600)
POUNDS_TO_KILOGRAMS = Decimal("0.45359237")
STOCK_QUANTUM = Decimal("0.000001")
MONEY_QUANTUM = Decimal("0.01")


def stock_quantity(unit_type: str, quantity: Decimal, unit: str) -> Decimal:
    if unit_type == "PESO":
        if unit not in {"KG", "LB"}:
            raise HTTPException(status_code=422, detail="Selecciona kg o lb para este producto")
        kilograms = quantity if unit == "KG" else quantity * POUNDS_TO_KILOGRAMS
        stock_amount = kilograms.quantize(STOCK_QUANTUM)
        if stock_amount == 0:
            raise HTTPException(
                status_code=422, detail="La cantidad debe ser suficiente para medir 0.000001 kg"
            )
        return stock_amount
    if unit != "UNIDAD":
        raise HTTPException(status_code=422, detail="Este producto se maneja por unidades")
    if quantity != quantity.to_integral_value():
        raise HTTPException(
            status_code=422, detail="La cantidad de productos por unidad debe ser entera"
        )
    return quantity


def unit_cost_in_stock_unit(unit_type: str, unit_cost: Decimal, unit: str) -> Decimal:
    if unit_type == "PESO" and unit == "LB":
        return (unit_cost / POUNDS_TO_KILOGRAMS).quantize(MONEY_QUANTUM)
    return unit_cost


def sale_price_for_unit(product: Product, unit: str) -> Decimal:
    if product.unit_type == "PESO":
        if unit == "KG":
            return product.sale_price_per_kg
        if unit == "LB":
            return product.sale_price_per_lb
        raise HTTPException(status_code=422, detail="Selecciona kg o lb para este producto")
    if unit != "UNIDAD":
        raise HTTPException(status_code=422, detail="Este producto se maneja por unidades")
    return product.sale_price


def unit_cost_for_sale(product: Product, unit: str) -> Decimal:
    if product.unit_type == "PESO" and unit == "LB":
        return (product.unit_cost * POUNDS_TO_KILOGRAMS).quantize(MONEY_QUANTUM)
    return product.unit_cost


def quantity_for_api(quantity: Decimal, unit: str) -> int | float:
    return int(quantity) if unit == "UNIDAD" else float(quantity)


def audit(db: Session, user: User, action: str, entity: str, entity_id: int | None = None) -> None:
    db.add(AuditLog(user_id=user.id, action=action, entity=entity, entity_id=entity_id))


def smtp_is_configured() -> bool:
    return bool(
        settings.smtp_host
        and settings.smtp_from_email
        and bool(settings.smtp_username) == bool(settings.smtp_password)
    )


def send_notification_email(recipient: str, subject: str, body: str) -> None:
    if not smtp_is_configured():
        raise RuntimeError("El servidor SMTP no está configurado correctamente.")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from_email
    message["To"] = recipient
    message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        smtp.ehlo()
        if settings.smtp_starttls:
            smtp.starttls()
            smtp.ehlo()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


def notify_stock_threshold(
    db: Session, product: Product, previous_quantity: int, *, force: bool = False
) -> None:
    app_settings = db.get(AppSettings, 1)
    if (
        app_settings is None
        or not app_settings.notify_low_stock
        or not app_settings.notification_email
    ):
        return
    threshold = app_settings.low_stock_threshold
    if product.quantity > threshold or (not force and previous_quantity <= threshold):
        return
    try:
        send_notification_email(
            app_settings.notification_email,
            f"Stock bajo: {product.name}",
            f"{product.name} ({product.code}) tiene {product.quantity} unidades. "
            f"El umbral configurado es {threshold}.",
        )
    except (OSError, RuntimeError, smtplib.SMTPException):
        logger.exception("No se pudo enviar el aviso de stock bajo del producto %s", product.id)


def notify_pending_account(db: Session, user: User) -> None:
    app_settings = db.get(AppSettings, 1)
    if (
        app_settings is None
        or not app_settings.notify_pending_users
        or not app_settings.notification_email
    ):
        return
    try:
        send_notification_email(
            app_settings.notification_email,
            f"Nueva solicitud de acceso a {app_settings.company_name}",
            f"{user.full_name} ({user.email}) solicitó acceso. "
            "Revisa la solicitud en Usuarios y permisos.",
        )
    except (OSError, RuntimeError, smtplib.SMTPException):
        logger.exception("No se pudo notificar la nueva solicitud de usuario %s", user.id)


def get_app_settings(db: Session) -> AppSettings:
    app_settings = db.get(AppSettings, 1)
    if app_settings is None:
        app_settings = AppSettings(id=1)
        db.add(app_settings)
        db.commit()
        db.refresh(app_settings)
    return app_settings


def app_settings_response(app_settings: AppSettings) -> dict:
    return {
        "company_name": app_settings.company_name,
        "tax_id": app_settings.tax_id,
        "phone": app_settings.phone,
        "email": app_settings.email,
        "address": app_settings.address,
        "low_stock_threshold": app_settings.low_stock_threshold,
        "notification_email": app_settings.notification_email,
        "notify_low_stock": app_settings.notify_low_stock,
        "notify_pending_users": app_settings.notify_pending_users,
        "smtp_configured": smtp_is_configured(),
        "smtp_host": settings.smtp_host or None,
        "smtp_port": settings.smtp_port,
        "smtp_starttls": settings.smtp_starttls,
        "jwt_expire_minutes": settings.jwt_expire_minutes,
        "session_idle_timeout_minutes": SESSION_IDLE_TIMEOUT_MINUTES,
        "password_reset_expire_minutes": settings.password_reset_expire_minutes,
        "password_reset_cooldown_seconds": settings.password_reset_cooldown_seconds,
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/auth/register", response_model=UserOut, status_code=201)
def register(payload: RegisterInput, db: Session = Depends(get_db)) -> User:
    email = payload.email.lower()
    existing_user_id = db.scalar(select(User.id).where(func.lower(User.email) == email))
    if existing_user_id is not None:
        raise HTTPException(status_code=409, detail="El correo ya está registrado")

    user = User(
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        status="PENDIENTE",
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        existing_user_id = db.scalar(select(User.id).where(func.lower(User.email) == email))
        if existing_user_id is not None:
            raise HTTPException(status_code=409, detail="El correo ya está registrado") from None

        original_error = error.orig
        diagnostic = getattr(original_error, "diag", None)
        logger.error(
            "Falló el registro de una solicitud de acceso "
            "(database_error=%s, sqlstate=%s, constraint=%s)",
            type(original_error).__name__,
            getattr(original_error, "sqlstate", None),
            getattr(diagnostic, "constraint_name", None),
        )
        raise HTTPException(
            status_code=500,
            detail=(
                "No se pudo registrar la solicitud. Intenta de nuevo o "
                "contacta al administrador."
            ),
        ) from None
    db.refresh(user)
    notify_pending_account(db, user)
    return user


@app.post("/auth/login", response_model=TokenOut)
def login(payload: LoginInput, db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos")
    if user.status != "APROBADA" or not user.active:
        raise HTTPException(status_code=403, detail="La cuenta está pendiente o suspendida")
    now = datetime.now(UTC)
    db.execute(delete(AuthSession).where(AuthSession.last_activity_at < now - timedelta(days=1)))
    session_id = secrets.token_urlsafe(32)
    db.add(AuthSession(id=session_id, user_id=user.id, last_activity_at=now))
    db.commit()
    return {"access_token": create_access_token(user, session_id), "user": user}


@app.post("/auth/heartbeat")
def refresh_auth_session(
    request: Request, user: User = Depends(get_current_user)
) -> dict[str, str]:
    return {
        "access_token": create_access_token(user, request.state.auth_session_id),
    }


@app.post("/auth/logout", status_code=204)
def logout(
    request: Request,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    auth_session = db.get(AuthSession, request.state.auth_session_id)
    if auth_session is not None:
        db.delete(auth_session)
        db.commit()


@app.post("/auth/password-reset/request")
def request_password_reset(
    payload: PasswordResetRequest, db: Session = Depends(get_db)
) -> dict[str, str]:
    if not settings.smtp_host or not settings.smtp_from_email:
        raise HTTPException(
            status_code=503,
            detail="La recuperación por correo no está configurada. Contacta al administrador.",
        )
    if bool(settings.smtp_username) != bool(settings.smtp_password):
        raise HTTPException(
            status_code=503,
            detail="La configuración SMTP está incompleta. Contacta al administrador.",
        )

    user = db.scalar(
        select(User).where(User.email == payload.email.lower()).with_for_update()
    )
    if user is not None and user.active and user.status == "APROBADA":
        now = datetime.now(UTC)
        last_request = user.password_reset_requested_at
        if last_request is not None and last_request.tzinfo is None:
            last_request = last_request.replace(tzinfo=UTC)
        cooldown_elapsed = last_request is None or (
            now - last_request
        ).total_seconds() >= settings.password_reset_cooldown_seconds
        if cooldown_elapsed:
            token = secrets.token_urlsafe(32)
            user.password_reset_token_hash = hashlib.sha256(token.encode()).hexdigest()
            user.password_reset_expires_at = now + timedelta(
                minutes=settings.password_reset_expire_minutes
            )
            user.password_reset_requested_at = now
            db.commit()
            try:
                send_password_reset_email(user.email, token)
            except (OSError, RuntimeError, smtplib.SMTPException) as error:
                user.password_reset_token_hash = None
                user.password_reset_expires_at = None
                user.password_reset_requested_at = None
                db.commit()
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "No se pudo enviar el correo. Intenta más tarde o contacta al "
                        "administrador."
                    ),
                ) from error

    return {
        "message": "Si existe una cuenta activa con ese correo, recibirás instrucciones para "
        "restablecer tu contraseña."
    }


@app.post("/auth/password-reset/confirm")
def confirm_password_reset(
    payload: PasswordResetConfirm, db: Session = Depends(get_db)
) -> dict[str, str]:
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    result = db.execute(
        update(User)
        .where(
            User.password_reset_token_hash == token_hash,
            User.password_reset_expires_at > datetime.now(UTC),
            User.active.is_(True),
            User.status == "APROBADA",
        )
        .values(
            password_hash=hash_password(payload.password),
            password_reset_token_hash=None,
            password_reset_expires_at=None,
            password_reset_requested_at=None,
        )
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=400, detail="El enlace no es válido o ya venció. Solicita uno nuevo."
        )
    db.commit()
    return {"message": "Contraseña actualizada. Ya puedes iniciar sesión."}


@app.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@app.patch("/auth/me", response_model=UserOut)
def update_my_profile(
    payload: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    full_name = payload.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=422, detail="El nombre debe tener al menos 2 caracteres")
    user.full_name = full_name
    audit(db, user, "ACTUALIZAR_PERFIL", "users", user.id)
    db.commit()
    db.refresh(user)
    return user


def profile_image_directory() -> Path:
    directory = Path(settings.profile_image_dir)
    return directory if directory.is_absolute() else PROJECT_ROOT / directory


@app.post("/auth/me/image")
async def upload_my_profile_image(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_PRODUCT_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="La imagen no puede superar los 5 MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(content))
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise HTTPException(status_code=415, detail="Usa una imagen JPG, PNG o WebP")
            if image.width * image.height > MAX_PRODUCT_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=413, detail="La imagen excede el máximo de 25 megapíxeles"
                )
            image.verify()
            image = Image.open(io.BytesIO(content))
            image.load()
            image.thumbnail((600, 600), Image.Resampling.LANCZOS)
            image = image.convert(
                "RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB"
            )
            output = io.BytesIO()
            image.save(output, format="WEBP", quality=85, method=6)
            normalized_image = output.getvalue()
    except HTTPException:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        UnidentifiedImageError,
    ) as error:
        raise HTTPException(status_code=422, detail="El archivo no es una imagen válida") from error

    user.profile_image_data = normalized_image
    user.profile_image_filename = None
    try:
        audit(db, user, "ACTUALIZAR_FOTO_PERFIL", "users", user.id)
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("No se pudo guardar la foto de perfil del usuario %s", user.id)
        raise HTTPException(
            status_code=500, detail="No se pudo guardar la foto de perfil"
        ) from error

    return {"profile_image_available": True}


@app.get("/auth/me/image")
def get_my_profile_image(user: User = Depends(get_current_user)) -> Response:
    if user.profile_image_data:
        return Response(
            content=user.profile_image_data,
            media_type="image/webp",
            headers={"Cache-Control": "private, max-age=3600"},
        )
    if not user.profile_image_filename:
        raise HTTPException(status_code=404, detail="Todavía no tienes una foto de perfil")
    directory = profile_image_directory().resolve()
    image_path = (directory / user.profile_image_filename).resolve()
    if image_path.parent != directory or image_path.suffix != ".webp":
        logger.error("La referencia de foto de perfil del usuario %s no es válida", user.id)
        raise HTTPException(status_code=404, detail="Foto de perfil no encontrada")
    if not image_path.is_file():
        logger.error("No se encontró la foto de perfil del usuario %s", user.id)
        raise HTTPException(status_code=404, detail="Foto de perfil no encontrada")
    return FileResponse(
        image_path,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.get("/auth/requests", response_model=list[UserOut])
def pending_users(_: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[User]:
    return list(db.scalars(select(User).where(User.status == "PENDIENTE").order_by(User.id)))


@app.post("/auth/requests/{user_id}/approve", response_model=UserOut)
def approve_user(
    user_id: int,
    payload: ApprovalIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada")
    user.status = "APROBADA"
    user.role = payload.role
    audit(db, admin, "APROBAR_USUARIO", "users", user.id)
    db.commit()
    db.refresh(user)
    return user


@app.post("/auth/requests/{user_id}/reject", status_code=204)
def reject_user(
    user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> None:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada")
    user.status = "RECHAZADA"
    audit(db, admin, "RECHAZAR_USUARIO", "users", user.id)
    db.commit()


@app.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id.desc())))


@app.get("/settings")
def read_settings(
    _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    return app_settings_response(get_app_settings(db))


@app.put("/settings")
def update_settings(
    payload: AppSettingsIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if payload.notify_low_stock or payload.notify_pending_users:
        if not payload.notification_email:
            raise HTTPException(
                status_code=422,
                detail="Configura un correo destinatario para activar las notificaciones.",
            )
        if not smtp_is_configured():
            raise HTTPException(
                status_code=503,
                detail="Configura SMTP en el entorno de la API antes de activar notificaciones.",
            )
    app_settings = get_app_settings(db)
    for key, value in payload.model_dump().items():
        setattr(app_settings, key, value)
    audit(db, admin, "ACTUALIZAR", "app_settings", app_settings.id)
    db.commit()
    db.refresh(app_settings)
    return app_settings_response(app_settings)


@app.get("/settings/backup")
def download_backup(
    admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> Response:
    db.add(AuditLog(user_id=admin.id, action="DESCARGAR_RESPALDO", entity="database"))
    db.commit()
    tables = {}
    connection = db.connection()
    for table in Base.metadata.sorted_tables:
        rows = connection.execute(table.select()).mappings()
        tables[table.name] = [dict(row) for row in rows]
    content = json.dumps(
        {
            "format": "stockflow-json-backup-v1",
            "generated_at": datetime.now(UTC).isoformat(),
            "tables": tables,
        },
        ensure_ascii=False,
        default=str,
        separators=(",", ":"),
    )
    filename = f"stockflow-backup-{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.patch("/users/{user_id}/status", response_model=UserOut)
def set_user_status(
    user_id: int,
    active: bool,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if user.id == admin.id and not active:
        raise HTTPException(status_code=400, detail="No puede suspender su propia cuenta")
    user.active = active
    audit(db, admin, "ACTUALIZAR_ESTADO_USUARIO", "users", user.id)
    db.commit()
    db.refresh(user)
    return user


@app.get("/categories")
def list_categories(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list:
    rows = db.execute(
        select(Category, func.count(Product.id))
        .outerjoin(Product, Product.category_id == Category.id)
        .group_by(Category.id)
        .order_by(Category.name)
    )
    return [
        {
            "id": c.id,
            "name": c.name,
            "description": c.description,
            "active": c.active,
            "products": n,
        }
        for c, n in rows
    ]


@app.post("/categories", status_code=201, response_model=None)
def create_category(
    payload: CategoryIn, user: User = Depends(require_admin), db: Session = Depends(get_db)
) -> Category:
    return create_record(db, user, Category(**payload.model_dump()), "categories")


@app.put("/categories/{record_id}", response_model=None)
def update_category(
    record_id: int,
    payload: CategoryIn,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Category:
    return update_record(db, user, Category, record_id, payload.model_dump(), "categories")


@app.get("/suppliers", response_model=None)
def list_suppliers(
    active: bool | None = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Supplier]:
    query = select(Supplier)
    if active is not None:
        query = query.where(Supplier.active == active)
    return list(db.scalars(query.order_by(Supplier.name)))


@app.post("/suppliers", status_code=201, response_model=None)
def create_supplier(
    payload: SupplierIn, user: User = Depends(require_admin), db: Session = Depends(get_db)
) -> Supplier:
    return create_record(db, user, Supplier(**payload.model_dump()), "suppliers")


@app.put("/suppliers/{record_id}", response_model=None)
def update_supplier(
    record_id: int,
    payload: SupplierIn,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Supplier:
    return update_record(db, user, Supplier, record_id, payload.model_dump(), "suppliers")


@app.get("/customers", response_model=None)
def list_customers(
    active: bool | None = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Customer]:
    query = select(Customer)
    if active is not None:
        query = query.where(Customer.active == active)
    return list(db.scalars(query.order_by(Customer.name)))


@app.post("/customers", status_code=201, response_model=None)
def create_customer(
    payload: CustomerIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Customer:
    return create_record(db, user, Customer(**payload.model_dump()), "customers")


@app.put("/customers/{record_id}", response_model=None)
def update_customer(
    record_id: int,
    payload: CustomerIn,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Customer:
    return update_record(db, user, Customer, record_id, payload.model_dump(), "customers")


def create_record(db: Session, user: User, record: object, entity: str):
    db.add(record)
    try:
        db.flush()
        audit(db, user, "CREAR", entity, record.id)
        db.commit()
        db.refresh(record)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Ya existe un registro con esos datos"
        ) from None
    return record


def update_record(db: Session, user: User, model: type, record_id: int, data: dict, entity: str):
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Registro no encontrado")
    for key, value in data.items():
        setattr(record, key, value)
    audit(db, user, "ACTUALIZAR", entity, record_id)
    try:
        db.commit()
        db.refresh(record)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Ya existe un registro con esos datos"
        ) from None
    return record


@app.get("/products")
def list_products(
    q: str | None = None,
    category_id: int | None = None,
    supplier_id: int | None = None,
    active: bool | None = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = select(
        Product,
        (
            Product.image_data.is_not(None) | Product.image_filename.is_not(None)
        ).label("image_available"),
    ).options(
        joinedload(Product.category),
        joinedload(Product.supplier),
    )
    if q:
        query = query.where((Product.name.ilike(f"%{q}%")) | (Product.code.ilike(f"%{q}%")))
    if category_id is not None:
        query = query.where(Product.category_id == category_id)
    if supplier_id is not None:
        query = query.where(Product.supplier_id == supplier_id)
    if active is not None:
        query = query.where(Product.active == active)
    return [
        {
            "id": p.id,
            "code": p.code,
            "name": p.name,
            "description": p.description,
            "category_id": p.category_id,
            "category": p.category.name if p.category else None,
            "supplier_id": p.supplier_id,
            "supplier": p.supplier.name if p.supplier else None,
            "quantity": quantity_for_api(
                p.quantity, "KG" if p.unit_type == "PESO" else "UNIDAD"
            ),
            "minimum_stock": p.minimum_stock,
            "unit_cost": p.unit_cost,
            "sale_price": p.sale_price,
            "unit_type": p.unit_type,
            "sale_price_per_kg": p.sale_price_per_kg,
            "sale_price_per_lb": p.sale_price_per_lb,
            "vat_rate": p.vat_rate,
            "active": p.active,
            "image_available": image_available,
            "stock_status": "AGOTADO"
            if p.quantity == 0
            else ("STOCK BAJO" if p.quantity <= p.minimum_stock else "DISPONIBLE"),
        }
        for p, image_available in db.execute(query.order_by(Product.name))
    ]


def product_image_directory() -> Path:
    directory = Path(settings.product_image_dir)
    return directory if directory.is_absolute() else PROJECT_ROOT / directory


@app.post("/products/{product_id}/image", status_code=201)
async def upload_product_image(
    product_id: int,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, int | bool]:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_PRODUCT_IMAGE_BYTES:
            raise HTTPException(
                status_code=413, detail="La imagen no puede superar los 5 MB"
            )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(content))
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise HTTPException(
                    status_code=415, detail="Usa una imagen JPG, PNG o WebP"
                )
            if image.width * image.height > MAX_PRODUCT_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=413, detail="La imagen excede el máximo de 25 megapíxeles"
                )
            image.verify()
            image = Image.open(io.BytesIO(content))
            image.load()
            image.thumbnail(PRODUCT_IMAGE_SIZE, Image.Resampling.LANCZOS)
            image = image.convert(
                "RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB"
            )
            output = io.BytesIO()
            image.save(output, format="WEBP", quality=85, method=6)
            normalized_image = output.getvalue()
    except HTTPException:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        UnidentifiedImageError,
    ) as error:
        raise HTTPException(status_code=422, detail="El archivo no es una imagen válida") from error

    product.image_data = normalized_image
    product.image_filename = None
    try:
        audit(db, admin, "ACTUALIZAR_IMAGEN", "products", product.id)
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("No se pudo guardar la imagen del producto %s", product_id)
        raise HTTPException(status_code=500, detail="No se pudo guardar la imagen") from error

    return {"product_id": product.id, "image_available": True}


@app.get("/products/{product_id}/image")
def get_product_image(
    product_id: int,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    if product.image_data:
        return Response(
            content=product.image_data,
            media_type="image/webp",
            headers={"Cache-Control": "private, max-age=3600"},
        )
    if not product.image_filename:
        raise HTTPException(status_code=404, detail="El producto no tiene imagen")

    directory = product_image_directory().resolve()
    image_path = (directory / product.image_filename).resolve()
    if image_path.parent != directory or image_path.suffix != ".webp":
        logger.error("La referencia de imagen del producto %s no es válida", product_id)
        raise HTTPException(status_code=404, detail="Imagen no encontrada")
    if not image_path.is_file():
        logger.error("No se encontró el archivo de imagen del producto %s", product_id)
        raise HTTPException(status_code=404, detail="Imagen no encontrada")
    return FileResponse(
        image_path,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.post("/products", status_code=201, response_model=None)
def create_product(
    payload: ProductIn, user: User = Depends(require_admin), db: Session = Depends(get_db)
) -> Product:
    if payload.category_id is not None and db.get(Category, payload.category_id) is None:
        raise HTTPException(status_code=404, detail="Categoría no encontrada")
    if payload.supplier_id is not None and db.get(Supplier, payload.supplier_id) is None:
        raise HTTPException(status_code=404, detail="Proveedor no encontrado")

    data = payload.model_dump()
    initial_quantity = data.pop("quantity")
    product = Product(**data, quantity=0)
    db.add(product)
    try:
        db.flush()
        if initial_quantity:
            product.quantity = initial_quantity
            db.add(
                InventoryMovement(
                    product_id=product.id,
                    movement_type="ENTRADA",
                    quantity=initial_quantity,
                    reason="Existencia inicial",
                    user_id=user.id,
                )
            )
        audit(db, user, "CREAR", "products", product.id)
        db.commit()
        db.refresh(product)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El código de producto ya existe") from None
    notify_stock_threshold(db, product, 0, force=True)
    return product


@app.put("/products/{product_id}", response_model=None)
def update_product(
    product_id: int,
    payload: ProductIn,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    if payload.category_id is not None and db.get(Category, payload.category_id) is None:
        raise HTTPException(status_code=404, detail="Categoría no encontrada")
    if payload.supplier_id is not None and db.get(Supplier, payload.supplier_id) is None:
        raise HTTPException(status_code=404, detail="Proveedor no encontrado")
    if payload.unit_type != product.unit_type:
        raise HTTPException(
            status_code=409,
            detail="No se puede cambiar la unidad de medida de un producto existente",
        )
    if not payload.active and product.active and product.quantity > 0:
        raise HTTPException(
            status_code=409,
            detail="Retira el producto con la acción de eliminación para registrar su salida.",
        )

    data = payload.model_dump(exclude={"quantity"})
    for key, value in data.items():
        setattr(product, key, value)
    audit(db, user, "ACTUALIZAR", "products", product.id)
    try:
        db.commit()
        db.refresh(product)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El código de producto ya existe") from None
    return product


@app.delete("/products/{product_id}", status_code=204)
def archive_product(
    product_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    product = db.scalar(select(Product).where(Product.id == product_id).with_for_update())
    if product is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    if not product.active:
        return
    if product.quantity > 0:
        db.add(
            InventoryMovement(
                product_id=product.id,
                movement_type="SALIDA",
                quantity=-product.quantity,
                reason="Retiro del inventario por eliminación del producto",
                user_id=admin.id,
            )
        )
        product.quantity = 0
    product.active = False
    audit(db, admin, "RETIRAR", "products", product.id)
    try:
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("No se pudo retirar el producto %s del inventario", product_id)
        raise HTTPException(
            status_code=500, detail="No se pudo retirar el producto del inventario"
        ) from error


@app.post("/inventory/movements", status_code=201, response_model=None)
def create_movement(
    payload: MovementIn,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> InventoryMovement:
    product = db.scalar(select(Product).where(Product.id == payload.product_id).with_for_update())
    if product is None or not product.active:
        raise HTTPException(status_code=404, detail="Producto no encontrado o inactivo")
    movement_unit = "KG" if product.unit_type == "PESO" else "UNIDAD"
    requested_quantity = stock_quantity(product.unit_type, payload.quantity, movement_unit)
    if payload.movement_type == "AJUSTE":
        difference = requested_quantity - product.quantity
        if difference == 0:
            raise HTTPException(status_code=400, detail="La existencia ya coincide con el ajuste")
        movement_quantity = difference
    else:
        movement_quantity = (
            requested_quantity
            if payload.movement_type == "ENTRADA"
            else -requested_quantity
        )
    if product.quantity + movement_quantity < 0:
        raise HTTPException(status_code=409, detail="Existencias insuficientes")
    previous_quantity = product.quantity
    product.quantity += movement_quantity
    movement = InventoryMovement(
        product_id=product.id,
        movement_type=payload.movement_type,
        quantity=movement_quantity,
        reason=payload.reason,
        user_id=user.id,
    )
    db.add(movement)
    audit(db, user, payload.movement_type, "products", product.id)
    db.commit()
    db.refresh(movement)
    if movement_quantity < 0:
        notify_stock_threshold(db, product, previous_quantity)
    return movement


@app.get("/inventory/movements")
def list_movements(
    product_id: int | None = None,
    movement_type: str | None = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = select(InventoryMovement).options(
        joinedload(InventoryMovement.product), joinedload(InventoryMovement.user)
    )
    if product_id is not None:
        query = query.where(InventoryMovement.product_id == product_id)
    if movement_type:
        query = query.where(InventoryMovement.movement_type == movement_type)
    return [
        {
            "id": m.id,
            "product": m.product.name,
            "product_id": m.product_id,
            "type": m.movement_type,
            "quantity": quantity_for_api(
                m.quantity, "KG" if m.product.unit_type == "PESO" else "UNIDAD"
            ),
            "unit": "KG" if m.product.unit_type == "PESO" else "UNIDAD",
            "reason": m.reason,
            "user": m.user.full_name if m.user else "Sistema",
            "created_at": m.created_at,
        }
        for m in db.scalars(query.order_by(InventoryMovement.created_at.desc()).limit(500))
    ]


@app.post("/sales", status_code=201)
def create_sale(
    payload: SaleIn,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if payload.customer_id is not None and not db.get(Customer, payload.customer_id):
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    if payload.discount < 0:
        raise HTTPException(status_code=422, detail="El descuento no puede ser negativo")
    existing = db.scalar(select(Sale).where(Sale.idempotency_key == idempotency_key))
    if existing:
        return sale_response(existing)

    if len({item.product_id for item in payload.items}) != len(payload.items):
        raise HTTPException(status_code=422, detail="No repita productos en la misma venta")

    quantities: dict[int, Decimal] = defaultdict(lambda: Decimal("0"))
    for line in payload.items:
        product = db.get(Product, line.product_id)
        if product is None or not product.active:
            raise HTTPException(
                status_code=404, detail="Uno o más productos no existen o están inactivos"
            )
        quantities[line.product_id] += stock_quantity(product.unit_type, line.quantity, line.unit)
    products = list(
        db.scalars(
            select(Product)
            .where(Product.id.in_(sorted(quantities)), Product.active.is_(True))
            .order_by(Product.id)
            .with_for_update()
        )
    )
    if len(products) != len(quantities):
        raise HTTPException(
            status_code=404, detail="Uno o más productos no existen o están inactivos"
        )
    by_id = {p.id: p for p in products}
    previous_quantities = {product_id: product.quantity for product_id, product in by_id.items()}
    for product_id, quantity in quantities.items():
        if by_id[product_id].quantity < quantity:
            raise HTTPException(
                status_code=409,
                detail=f"Existencias insuficientes para {by_id[product_id].name}",
            )
    line_prices = [
        sale_price_for_unit(by_id[item.product_id], item.unit) for item in payload.items
    ]
    subtotal = sum(
        (price * item.quantity for item, price in zip(payload.items, line_prices, strict=True)),
        Decimal("0"),
    )
    tax_amounts = [
        (price * item.quantity * by_id[item.product_id].vat_rate / Decimal("100")).quantize(
            MONEY_QUANTUM
        )
        for item, price in zip(payload.items, line_prices, strict=True)
    ]
    tax_total = sum(tax_amounts, Decimal("0"))
    if payload.discount > subtotal:
        raise HTTPException(status_code=422, detail="El descuento supera el subtotal")

    sale = Sale(
        customer_id=payload.customer_id,
        user_id=user.id,
        payment_method=payload.payment_method,
        subtotal=subtotal,
        discount=payload.discount,
        total=subtotal + tax_total - payload.discount,
        notes=payload.notes,
        idempotency_key=idempotency_key,
    )
    db.add(sale)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        previous = db.scalar(select(Sale).where(Sale.idempotency_key == idempotency_key))
        if previous:
            return sale_response(previous)
        raise HTTPException(status_code=409, detail="No fue posible confirmar la venta") from None
    for product_id, quantity in quantities.items():
        product = by_id[product_id]
        product.quantity -= quantity
    for line, unit_price, tax_amount in zip(
        payload.items, line_prices, tax_amounts, strict=True
    ):
        product = by_id[line.product_id]
        sale.items.append(
            SaleItem(
                product_id=product.id,
                quantity=line.quantity,
                unit=line.unit,
                unit_price=unit_price,
                unit_cost=unit_cost_for_sale(product, line.unit),
                tax_rate=product.vat_rate,
                tax_amount=tax_amount,
            )
        )
        db.add(
            InventoryMovement(
                product_id=product.id,
                movement_type="SALIDA",
                quantity=-stock_quantity(product.unit_type, line.quantity, line.unit),
                reason=f"Venta #{sale.id}",
                user_id=user.id,
            )
        )
    audit(db, user, "CONFIRMAR", "sales", sale.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = db.scalar(select(Sale).where(Sale.idempotency_key == idempotency_key))
        if previous:
            return sale_response(previous)
        raise HTTPException(status_code=409, detail="No fue posible confirmar la venta") from None
    db.refresh(sale)
    for product_id, previous_quantity in previous_quantities.items():
        notify_stock_threshold(db, by_id[product_id], previous_quantity)
    return sale_response(sale)


def sale_response(sale: Sale) -> dict:
    return {
        "id": sale.id,
        "status": sale.status,
        "subtotal": sale.subtotal,
        "tax_total": sale.total - sale.subtotal + sale.discount,
        "discount": sale.discount,
        "total": sale.total,
        "payment_method": sale.payment_method,
        "created_at": sale.created_at,
    }


@app.get("/sales")
def list_sales(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    sales = db.scalars(
        select(Sale)
        .options(
            joinedload(Sale.customer),
            joinedload(Sale.items).joinedload(SaleItem.product),
        )
        .order_by(Sale.created_at.desc())
        .limit(500)
    ).unique()
    return [sale_invoice_response(sale) for sale in sales]


def sale_invoice_response(sale: Sale) -> dict:
    return {
        **sale_response(sale),
        "customer": sale.customer.name if sale.customer else "Venta mostrador",
        "items": [
            {
                "product": item.product.name,
                "code": item.product.code,
                "quantity": quantity_for_api(item.quantity, item.unit),
                "unit": item.unit,
                "unit_price": item.unit_price,
                "subtotal": item.unit_price * item.quantity,
                "tax_rate": item.tax_rate,
                "tax_amount": item.tax_amount,
            }
            for item in sale.items
        ],
    }


@app.get("/sales/{sale_id}")
def get_sale(
    sale_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    sale = db.scalar(
        select(Sale)
        .where(Sale.id == sale_id)
        .options(joinedload(Sale.items).joinedload(SaleItem.product))
    )
    if sale is None:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    return sale_invoice_response(sale)


@app.post("/purchases", status_code=201, response_model=None)
def create_purchase(
    payload: PurchaseIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Purchase:
    if payload.supplier_id is not None and not db.get(Supplier, payload.supplier_id):
        raise HTTPException(status_code=404, detail="Proveedor no encontrado")
    new_product_lines = [line for line in payload.items if line.new_product is not None]
    if new_product_lines and user.role != "ADMIN_TOTAL":
        raise HTTPException(
            status_code=403,
            detail="Solo un administrador puede crear productos desde una compra",
        )

    existing_product_lines = [line for line in payload.items if line.product_id is not None]
    product_ids = {line.product_id for line in existing_product_lines}
    if len(product_ids) != len(existing_product_lines):
        raise HTTPException(status_code=422, detail="No repita productos en la misma compra")
    products = {}
    if product_ids:
        products = {
            product.id: product
            for product in db.scalars(
                select(Product).where(
                    Product.id.in_(product_ids),
                    Product.active.is_(True),
                )
            )
        }
    if len(products) != len(product_ids):
        raise HTTPException(status_code=404, detail="Producto no encontrado o inactivo")

    new_codes = [line.new_product.code for line in new_product_lines]
    if len(set(new_codes)) != len(new_codes):
        raise HTTPException(status_code=409, detail="No repita códigos de producto en la compra")
    if new_codes and db.scalar(select(Product.id).where(Product.code.in_(new_codes))) is not None:
        raise HTTPException(status_code=409, detail="El código de producto ya existe")
    for line in new_product_lines:
        if (
            line.new_product.category_id is not None
            and db.get(Category, line.new_product.category_id) is None
        ):
            raise HTTPException(status_code=404, detail="Categoría no encontrada")
        if line.new_product.unit_type == "PESO" and line.unit not in {"KG", "LB"}:
            raise HTTPException(status_code=422, detail="Selecciona kg o lb para este producto")
        if line.new_product.unit_type == "UNIDAD" and line.unit != "UNIDAD":
            raise HTTPException(status_code=422, detail="Este producto se maneja por unidades")
        stock_quantity(line.new_product.unit_type, line.quantity, line.unit)
        if line.new_product.category_name:
            line.new_product.category_name = line.new_product.category_name.strip()
            if not line.new_product.category_name:
                raise HTTPException(status_code=422, detail="La categoría no puede estar vacía")

    for line in existing_product_lines:
        product = products[line.product_id]
        stock_quantity(product.unit_type, line.quantity, line.unit)

    total = sum((line.unit_cost * line.quantity for line in payload.items), Decimal("0"))
    purchase = Purchase(
        supplier_id=payload.supplier_id,
        user_id=user.id,
        invoice_number=payload.invoice_number,
        notes=payload.notes,
        total=total,
    )
    resolved_products = []
    categories_by_name: dict[str, Category] = {}
    try:
        for line in payload.items:
            if line.new_product is None:
                resolved_products.append(products[line.product_id])
                continue
            category_id = line.new_product.category_id
            category_name = line.new_product.category_name
            if category_id is None and category_name:
                category_key = category_name.casefold()
                category = categories_by_name.get(category_key)
                if category is None:
                    category = db.scalar(
                        select(Category).where(func.lower(Category.name) == category_key)
                    )
                if category is None:
                    category = Category(name=category_name)
                    db.add(category)
                    db.flush()
                categories_by_name[category_key] = category
                category_id = category.id
            sale_price_per_kg = line.new_product.sale_price_per_kg
            if line.new_product.unit_type == "PESO":
                sale_price = line.new_product.sale_price_per_kg
            else:
                sale_price = line.new_product.sale_price
            product = Product(
                code=line.new_product.code,
                name=line.new_product.name,
                category_id=category_id,
                supplier_id=payload.supplier_id,
                quantity=0,
                unit_cost=unit_cost_in_stock_unit(
                    line.new_product.unit_type, line.unit_cost, line.unit
                ),
                sale_price=sale_price,
                unit_type=line.new_product.unit_type,
                sale_price_per_kg=sale_price_per_kg,
                sale_price_per_lb=line.new_product.sale_price_per_lb,
                vat_rate=line.new_product.vat_rate,
            )
            db.add(product)
            db.flush()
            audit(db, user, "CREAR", "products", product.id)
            resolved_products.append(product)

        purchase.items = [
            PurchaseItem(
                product=product,
                quantity=line.quantity,
                unit_cost=line.unit_cost,
                unit=line.unit,
            )
            for line, product in zip(payload.items, resolved_products, strict=True)
        ]
        db.add(purchase)
        db.flush()
        audit(db, user, "CREAR", "purchases", purchase.id)
        db.commit()
        db.refresh(purchase)
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="El código de uno de los productos ya existe",
        ) from error
    return purchase


@app.get("/purchases")
def list_purchases(
    _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict]:
    return [
        {
            "id": p.id,
            "supplier_id": p.supplier_id,
            "supplier": supplier_name or "Sin proveedor",
            "invoice_number": p.invoice_number,
            "status": p.status,
            "total": p.total,
            "created_at": p.created_at,
        }
        for p, supplier_name in db.execute(
            select(Purchase, Supplier.name)
            .outerjoin(Supplier, Supplier.id == Purchase.supplier_id)
            .order_by(Purchase.created_at.desc())
            .limit(500)
        )
    ]


@app.post("/purchases/{purchase_id}/receive")
def receive_purchase(
    purchase_id: int,
    payload: ReceiptIn,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=100),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    purchase = db.scalar(
        select(Purchase)
        .where(Purchase.id == purchase_id)
        .with_for_update()
    )
    if purchase is None:
        raise HTTPException(status_code=404, detail="Compra no encontrada")
    previous_receipt = db.scalar(
        select(PurchaseReceipt).where(PurchaseReceipt.idempotency_key == idempotency_key)
    )
    if previous_receipt:
        if previous_receipt.purchase_id != purchase.id:
            raise HTTPException(
                status_code=409,
                detail="La clave de recepción ya se utilizó para otra compra",
            )
        return {"id": purchase.id, "status": purchase.status}
    purchase_items = list(
        db.scalars(
            select(PurchaseItem)
            .where(PurchaseItem.purchase_id == purchase.id)
            .order_by(PurchaseItem.id)
        )
    )
    items = {item.id: item for item in purchase_items}
    quantities: dict[int, Decimal] = defaultdict(lambda: Decimal("0"))
    for receipt in payload.items:
        quantities[receipt.item_id] += receipt.quantity
    for item_id, quantity in quantities.items():
        item = items.get(item_id)
        if item is None or item.purchase_id != purchase.id:
            raise HTTPException(status_code=404, detail="Detalle de compra no encontrado")
        if item.received_quantity + quantity > item.quantity:
            raise HTTPException(status_code=409, detail="La recepción supera la cantidad pendiente")
    db.add(
        PurchaseReceipt(
            purchase_id=purchase.id,
            user_id=user.id,
            idempotency_key=idempotency_key,
        )
    )
    for item_id, quantity in quantities.items():
        item = items[item_id]
        product = db.scalar(select(Product).where(Product.id == item.product_id).with_for_update())
        if product is None:
            raise HTTPException(status_code=404, detail="Producto de la compra no encontrado")
        if not product.active:
            raise HTTPException(
                status_code=409,
                detail=(
                    "No se puede recibir una compra de un producto retirado; "
                    "reactívelo primero."
                ),
            )
        item.received_quantity += quantity
        base_quantity = stock_quantity(product.unit_type, quantity, item.unit)
        product.quantity += base_quantity
        product.unit_cost = unit_cost_in_stock_unit(
            product.unit_type, item.unit_cost, item.unit
        )
        db.add(
            InventoryMovement(
                product_id=product.id,
                movement_type="ENTRADA",
                quantity=base_quantity,
                reason=f"Recepción de compra #{purchase.id}",
                user_id=user.id,
            )
        )
    purchase.status = (
        "RECIBIDA"
        if all(item.received_quantity == item.quantity for item in purchase_items)
        else "PARCIAL"
    )
    audit(db, user, "RECIBIR", "purchases", purchase.id)
    try:
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("No se pudo registrar la recepción de la compra %s", purchase_id)
        raise HTTPException(
            status_code=500, detail="No se pudo registrar la recepción de la compra"
        ) from error
    return {"id": purchase.id, "status": purchase.status}


@app.get("/purchases/{purchase_id}")
def get_purchase(
    purchase_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    purchase = db.scalar(
        select(Purchase)
        .where(Purchase.id == purchase_id)
        .options(joinedload(Purchase.items).joinedload(PurchaseItem.product))
    )
    if purchase is None:
        raise HTTPException(status_code=404, detail="Compra no encontrada")
    supplier = db.get(Supplier, purchase.supplier_id) if purchase.supplier_id is not None else None
    return {
        "id": purchase.id,
        "supplier": supplier.name if supplier else "Sin proveedor",
        "invoice_number": purchase.invoice_number,
        "status": purchase.status,
        "total": purchase.total,
        "created_at": purchase.created_at,
        "items": [
            {
                "id": item.id,
                "product": item.product.name,
                "quantity": quantity_for_api(item.quantity, item.unit),
                "received_quantity": quantity_for_api(item.received_quantity, item.unit),
                "pending_quantity": quantity_for_api(
                    item.quantity - item.received_quantity, item.unit
                ),
                "unit_cost": item.unit_cost,
                "unit": item.unit,
            }
            for item in purchase.items
        ],
    }


@app.post("/orders", status_code=201)
def create_order(
    payload: OrderIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if payload.customer_id is not None and db.get(Customer, payload.customer_id) is None:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    product_ids = {line.product_id for line in payload.items}
    products = list(
        db.scalars(select(Product).where(Product.id.in_(product_ids), Product.active.is_(True)))
    )
    if len(products) != len(product_ids):
        raise HTTPException(
            status_code=404, detail="Uno o más productos no existen o están inactivos"
        )
    by_id = {product.id: product for product in products}
    quantities: dict[int, Decimal] = defaultdict(lambda: Decimal("0"))
    for line in payload.items:
        quantities[line.product_id] += stock_quantity(
            by_id[line.product_id].unit_type, line.quantity, line.unit
        )
    order = SalesOrder(customer_id=payload.customer_id, user_id=user.id, notes=payload.notes)
    order.items = [
        SalesOrderItem(
            product_id=product_id,
            quantity=quantity,
            unit="KG" if by_id[product_id].unit_type == "PESO" else "UNIDAD",
        )
        for product_id, quantity in quantities.items()
    ]
    db.add(order)
    db.flush()
    audit(db, user, "CREAR", "orders", order.id)
    db.commit()
    return {
        "id": order.id,
        "status": order.status,
        "availability": [
            {
                "product_id": product.id,
                "product": product.name,
                "requested": quantity_for_api(
                    quantities[product.id], "KG" if product.unit_type == "PESO" else "UNIDAD"
                ),
                "available": quantity_for_api(
                    product.quantity, "KG" if product.unit_type == "PESO" else "UNIDAD"
                ),
                "unit": "KG" if product.unit_type == "PESO" else "UNIDAD",
                "sufficient": product.quantity >= quantities[product.id],
            }
            for product in products
        ],
    }


@app.get("/orders")
def list_orders(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    orders = db.scalars(
        select(SalesOrder)
        .options(joinedload(SalesOrder.items))
        .order_by(SalesOrder.created_at.desc())
    )
    return [
        {
            "id": order.id,
            "customer_id": order.customer_id,
            "status": order.status,
            "items": len(order.items),
            "created_at": order.created_at,
        }
        for order in orders
    ]


@app.patch("/orders/{order_id}/status")
def update_order_status(
    order_id: int,
    new_status: str = Query(pattern="^(PENDIENTE|CONFIRMADO|EN_PREPARACION|COMPLETADO|CANCELADO)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    order.status = new_status
    audit(db, user, "ACTUALIZAR_ESTADO", "orders", order.id)
    db.commit()
    return {"id": order.id, "status": order.status}


@app.post("/sales/{sale_id}/cancel")
def cancel_sale(
    sale_id: int, user: User = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    sale = db.scalar(
        select(Sale).where(Sale.id == sale_id).options(joinedload(Sale.items)).with_for_update()
    )
    if sale is None:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    if sale.status != "CONFIRMADA":
        raise HTTPException(status_code=409, detail="La venta ya fue cancelada")
    for item in sale.items:
        product = db.scalar(select(Product).where(Product.id == item.product_id).with_for_update())
        if product is None:
            raise HTTPException(status_code=404, detail="Producto no encontrado")
        quantity = stock_quantity(product.unit_type, item.quantity, item.unit)
        product.quantity += quantity
        db.add(
            InventoryMovement(
                product_id=product.id,
                movement_type="ENTRADA",
                quantity=quantity,
                reason=f"Reversión de venta #{sale.id}",
                user_id=user.id,
            )
        )
    sale.status = "CANCELADA"
    audit(db, user, "CANCELAR", "sales", sale.id)
    db.commit()
    return sale_response(sale)


@app.get("/expenses", response_model=None)
def list_expenses(
    _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Expense]:
    return list(db.scalars(select(Expense).order_by(Expense.created_at.desc()).limit(500)))


@app.post("/expenses", status_code=201, response_model=None)
def create_expense(
    payload: ExpenseIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Expense:
    expense = Expense(**payload.model_dump(), user_id=user.id)
    return create_record(db, user, expense, "expenses")


@app.get("/dashboard")
def dashboard(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    now = datetime.now(UTC)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    product_stats = db.execute(
        select(
            func.count(Product.id),
            func.coalesce(func.sum(Product.quantity * Product.unit_cost), 0),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (Product.quantity > 0)
                            & (Product.quantity <= Product.minimum_stock),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(case((Product.quantity == 0, 1), else_=0)),
                0,
            ),
        ).where(Product.active.is_(True))
    ).one()
    sales_today = db.scalar(
        select(func.coalesce(func.sum(Sale.total), 0)).where(
            Sale.status == "CONFIRMADA", Sale.created_at >= day_start
        )
    )
    purchases_period = db.scalar(
        select(func.coalesce(func.sum(Purchase.total), 0)).where(
            Purchase.created_at >= now - timedelta(days=30)
        )
    )
    revenue_week = db.scalar(
        select(func.coalesce(func.sum(Sale.subtotal - Sale.discount), 0)).where(
            Sale.status == "CONFIRMADA", Sale.created_at >= now - timedelta(days=7)
        )
    )
    sale_costs = db.scalar(
        select(func.coalesce(func.sum(SaleItem.quantity * SaleItem.unit_cost), 0))
        .join(Sale)
        .where(Sale.status == "CONFIRMADA", Sale.created_at >= now - timedelta(days=7))
    )
    expenses = db.scalar(
        select(func.coalesce(func.sum(Expense.amount), 0)).where(
            Expense.created_at >= now - timedelta(days=7)
        )
    )
    return {
        "total_products": product_stats[0],
        "inventory_value": product_stats[1],
        "low_stock": product_stats[2],
        "out_of_stock": product_stats[3],
        "sales_today": sales_today,
        "purchases_30_days": purchases_period,
        "estimated_profit_7_days": (
            Decimal(revenue_week or 0) - Decimal(sale_costs or 0) - Decimal(expenses or 0)
        ),
        "top_products": top_products(db),
        "recent_movements": [
            {
                "product": m.product.name,
                "type": m.movement_type,
                "quantity": quantity_for_api(
                    m.quantity, "KG" if m.product.unit_type == "PESO" else "UNIDAD"
                ),
                "created_at": m.created_at,
            }
            for m in db.scalars(
                select(InventoryMovement)
                .options(joinedload(InventoryMovement.product))
                .order_by(InventoryMovement.created_at.desc())
                .limit(8)
            )
        ],
    }


def top_products(db: Session) -> list[dict]:
    rows = db.execute(
        select(Product.name, func.sum(SaleItem.quantity).label("units"))
        .join(SaleItem, SaleItem.product_id == Product.id)
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(Sale.status == "CONFIRMADA")
        .group_by(Product.id)
        .order_by(func.sum(SaleItem.quantity).desc())
        .limit(5)
    )
    return [{"product": name, "units": units} for name, units in rows]


@app.get("/reports/summary")
def report_summary(
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    start = start or datetime.now(UTC) - timedelta(days=30)
    end = end or datetime.now(UTC)
    sales = db.scalar(
        select(func.coalesce(func.sum(Sale.total), 0)).where(
            Sale.status == "CONFIRMADA", Sale.created_at >= start, Sale.created_at <= end
        )
    )
    costs = db.scalar(
        select(func.coalesce(func.sum(SaleItem.quantity * SaleItem.unit_cost), 0))
        .join(Sale)
        .where(Sale.status == "CONFIRMADA", Sale.created_at >= start, Sale.created_at <= end)
    )
    expenses = db.scalar(
        select(func.coalesce(func.sum(Expense.amount), 0)).where(
            Expense.created_at >= start, Expense.created_at <= end
        )
    )
    net_sales = db.scalar(
        select(func.coalesce(func.sum(Sale.subtotal - Sale.discount), 0)).where(
            Sale.status == "CONFIRMADA",
            Sale.created_at >= start,
            Sale.created_at <= end,
        )
    )
    report_sales = db.scalars(
        select(Sale)
        .where(
            Sale.status == "CONFIRMADA",
            Sale.created_at >= start,
            Sale.created_at <= end,
        )
        .order_by(Sale.created_at.desc())
    )
    return {
        "start": start,
        "end": end,
        "gross_revenue": sales,
        "product_cost": costs,
        "expenses": expenses,
        "estimated_profit": (
            Decimal(net_sales or 0) - Decimal(costs or 0) - Decimal(expenses or 0)
        ),
        "sales": [sale_response(sale) for sale in report_sales],
    }
