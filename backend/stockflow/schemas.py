from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginInput(BaseModel):
    email: EmailStr
    password: str


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=10, max_length=128)


class RegisterInput(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)


class UserOut(ORMModel):
    id: int
    email: EmailStr
    full_name: str
    role: str
    status: str
    active: bool
    profile_image_available: bool = False


class ProfileUpdate(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    active: bool = True


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    supplier_type: str = "Empresa"
    tax_id: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    address: str | None = None
    active: bool = True


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    identification: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    address: str | None = None
    active: bool = True


class AppSettingsIn(BaseModel):
    company_name: str = Field(min_length=1, max_length=160)
    tax_id: str | None = Field(default=None, max_length=60)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=1000)
    low_stock_threshold: int = Field(ge=0, le=1_000_000)
    notification_email: EmailStr | None = None
    notify_low_stock: bool = False
    notify_pending_users: bool = False


class ProductIn(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=160)
    description: str | None = None
    category_id: int | None = None
    supplier_id: int | None = None
    quantity: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=6, max_digits=14)
    minimum_stock: int = Field(default=0, ge=0)
    unit_cost: Decimal = Field(default=Decimal("0"), ge=0)
    sale_price: Decimal = Field(default=Decimal("0"), ge=0)
    unit_type: str = Field(default="UNIDAD", pattern="^(UNIDAD|PESO)$")
    sale_price_per_kg: Decimal = Field(default=Decimal("0"), ge=0)
    sale_price_per_lb: Decimal = Field(default=Decimal("0"), ge=0)
    vat_rate: Decimal = Field(default=Decimal("0"), ge=0, le=19)
    active: bool = True

    @model_validator(mode="after")
    def validate_quantity_and_tax(self):
        if self.unit_type == "UNIDAD" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("La existencia de productos por unidad debe ser un número entero")
        if self.vat_rate not in (Decimal("0"), Decimal("19")):
            raise ValueError("El IVA debe ser 0% o 19%")
        return self


class MovementIn(BaseModel):
    product_id: int
    movement_type: str = Field(pattern="^(ENTRADA|SALIDA|AJUSTE)$")
    quantity: Decimal = Field(ge=0, decimal_places=6, max_digits=14)
    reason: str = Field(min_length=3, max_length=255)

    @model_validator(mode="after")
    def validate_quantity(self):
        if self.movement_type != "AJUSTE" and self.quantity == 0:
            raise ValueError("La cantidad debe ser mayor que cero")
        return self


class SaleLineIn(BaseModel):
    product_id: int
    quantity: Decimal = Field(gt=0, decimal_places=6, max_digits=14)
    unit: str = Field(default="UNIDAD", pattern="^(UNIDAD|KG|LB)$")


class SaleIn(BaseModel):
    customer_id: int | None = None
    payment_method: str = "Efectivo"
    discount: Decimal = Field(default=Decimal("0"), ge=0)
    notes: str | None = None
    items: list[SaleLineIn] = Field(min_length=1)


class PurchaseNewProductIn(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=160)
    category_id: int | None = None
    category_name: str | None = Field(default=None, max_length=100)
    unit_type: str = Field(default="UNIDAD", pattern="^(UNIDAD|PESO)$")
    sale_price: Decimal = Field(ge=0)
    sale_price_per_kg: Decimal = Field(default=Decimal("0"), ge=0)
    sale_price_per_lb: Decimal = Field(default=Decimal("0"), ge=0)
    vat_rate: Decimal = Field(default=Decimal("0"), ge=0, le=19)

    @field_validator("code", "name")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("El código y el nombre son obligatorios")
        return value

    @field_validator("category_name")
    @classmethod
    def strip_category_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @model_validator(mode="after")
    def validate_tax(self):
        if self.vat_rate not in (Decimal("0"), Decimal("19")):
            raise ValueError("El IVA debe ser 0% o 19%")
        return self


class PurchaseLineIn(BaseModel):
    product_id: int | None = None
    new_product: PurchaseNewProductIn | None = None
    quantity: Decimal = Field(gt=0, decimal_places=6, max_digits=14)
    unit: str = Field(default="UNIDAD", pattern="^(UNIDAD|KG|LB)$")
    unit_cost: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def validate_product_source(self):
        if (self.product_id is None) == (self.new_product is None):
            raise ValueError("Selecciona un producto existente o ingresa uno nuevo")
        return self


class PurchaseIn(BaseModel):
    supplier_id: int | None = None
    invoice_number: str | None = None
    notes: str | None = None
    items: list[PurchaseLineIn] = Field(min_length=1)


class ReceiptLineIn(BaseModel):
    item_id: int
    quantity: Decimal = Field(gt=0, decimal_places=6, max_digits=14)


class ReceiptIn(BaseModel):
    items: list[ReceiptLineIn] = Field(min_length=1)


class OrderIn(BaseModel):
    customer_id: int | None = None
    notes: str | None = None
    items: list[SaleLineIn] = Field(min_length=1)


class ExpenseIn(BaseModel):
    concept: str = Field(min_length=1, max_length=180)
    category: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(gt=0)


class ApprovalIn(BaseModel):
    role: str = Field(default="EMPLEADO", pattern="^(EMPLEADO|ADMIN_TOTAL)$")
