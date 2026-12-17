from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://stockflow:stockflow@localhost:5432/stockflow"
    jwt_secret_key: str = Field(min_length=32)
    jwt_expire_minutes: int = Field(default=60, gt=0)
    password_reset_expire_minutes: int = Field(default=30, gt=0)
    app_base_url: str = "http://localhost:8501"
    smtp_host: str = ""
    smtp_port: int = Field(default=587, gt=0, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_starttls: bool = True
    password_reset_cooldown_seconds: int = Field(default=60, gt=0)
    product_image_dir: str = "data/product-images"
    profile_image_dir: str = "data/profile-images"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
