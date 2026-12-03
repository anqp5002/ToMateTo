"""Password recovery emails via SMTP with STARTTLS."""

import os
import smtplib
import ssl
from dataclasses import dataclass, field
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from typing import Protocol

from tomateto._stubs.errors import IntegrationError


class RecoveryEmail(Protocol):
    def send_reset_code(self, email: str, code: str) -> None: ...

    def send_password_changed(self, email: str) -> None: ...


@dataclass(frozen=True)
class SmtpRecoveryEmail:
    host: str
    sender: str
    port: int = 587
    timeout: float = 5
    username: str = ""
    password: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> "SmtpRecoveryEmail":
        return cls(
            host=os.getenv("EMAIL_SMTP_HOST", ""),
            sender=os.getenv("EMAIL_FROM", ""),
            port=int(os.getenv("EMAIL_SMTP_PORT", "587")),
            timeout=float(os.getenv("EMAIL_TIMEOUT_SECONDS", "5")),
            username=os.getenv("EMAIL_SMTP_USERNAME", ""),
            password=os.getenv("EMAIL_SMTP_PASSWORD", ""),
        )

    def send_reset_code(self, email: str, code: str) -> None:
        self._send(
            email, "Mã khôi phục ToMateTo", f"Mã xác minh của bạn là {code}. Mã có hạn 10 phút."
        )

    def send_password_changed(self, email: str) -> None:
        self._send(
            email, "Mật khẩu ToMateTo đã đổi", "Mật khẩu tài khoản của bạn vừa được đặt lại."
        )

    def _send(self, email: str, subject: str, body: str) -> None:
        if not self.host or not self.sender:
            raise IntegrationError("Dịch vụ email chưa được cấu hình.")
        try:
            message = EmailMessage()
            message["From"] = Address(addr_spec=self.sender)
            message["To"] = Address(addr_spec=email)
            message["Subject"] = subject
            message.set_content(body)
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(message)
        except (OSError, MessageError, ValueError):
            raise IntegrationError("Không gửi được email khôi phục.") from None
