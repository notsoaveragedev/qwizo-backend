import asyncio
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

SMTP_TIMEOUT_SECONDS = 10


@dataclass
class Email:
    to: str
    subject: str
    text: str


outbox: list[Email] = []


def build_message(email: Email) -> EmailMessage:
    message = EmailMessage()
    message["From"] = get_settings().email_from
    message["To"] = email.to
    message["Subject"] = email.subject
    message.set_content(email.text)
    return message


def deliver(message: EmailMessage, password: str) -> None:
    settings = get_settings()
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(settings.smtp_username, password)
        smtp.send_message(message)


async def send_email(to: str, subject: str, text: str) -> None:
    settings = get_settings()
    email = Email(to, subject, text)
    if settings.smtp_password is None:
        outbox.append(email)
        logger.info("email_not_sent_dev_mode", to=to, subject=subject, text=text)
        return

    try:
        await asyncio.to_thread(
            deliver, build_message(email), settings.smtp_password.get_secret_value()
        )
    except (smtplib.SMTPException, OSError):
        logger.exception("email_failed", subject=subject)
        return
    logger.info("email_sent", subject=subject)
