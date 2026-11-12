from email.message import EmailMessage
from smtplib import SMTP
from urllib.parse import quote

from stockflow.config import settings


def send_password_reset_email(email: str, token: str) -> None:
    if not settings.smtp_host or not settings.smtp_from_email:
        raise RuntimeError("Falta configurar SMTP_HOST y SMTP_FROM_EMAIL.")
    if bool(settings.smtp_username) != bool(settings.smtp_password):
        raise RuntimeError("SMTP_USERNAME y SMTP_PASSWORD deben configurarse juntos.")

    reset_url = f"{settings.app_base_url.rstrip('/')}/?reset_token={quote(token, safe='')}"
    message = EmailMessage()
    message["Subject"] = "Restablece tu contraseña de StockFlow"
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message.set_content(
        "Recibimos una solicitud para restablecer la contraseña de tu cuenta de StockFlow.\n\n"
        f"Abre este enlace para elegir una contraseña nueva:\n{reset_url}\n\n"
        f"El enlace vence en {settings.password_reset_expire_minutes} minutos y solo puede "
        "usarse una vez. Si no solicitaste el cambio, ignora este correo."
    )

    with SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        smtp.ehlo()
        if settings.smtp_starttls:
            smtp.starttls()
            smtp.ehlo()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)
