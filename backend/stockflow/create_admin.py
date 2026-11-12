from getpass import getpass

from sqlalchemy import select

from stockflow.database import SessionLocal
from stockflow.models import User
from stockflow.security import hash_password


def main() -> None:
    email = input("Correo del administrador: ").strip().lower()
    name = input("Nombre completo: ").strip()
    password = getpass("Contraseña (mínimo 10 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 10 or password != confirmation:
        raise SystemExit("Contraseña inválida o no coincide.")
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            raise SystemExit("Ese correo ya existe.")
        db.add(
            User(
                email=email,
                full_name=name,
                password_hash=hash_password(password),
                role="ADMIN_TOTAL",
                status="APROBADA",
                active=True,
            )
        )
        db.commit()
    print("Administrador inicial creado.")


if __name__ == "__main__":
    main()
