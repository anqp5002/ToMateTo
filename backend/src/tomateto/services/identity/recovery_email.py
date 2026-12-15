"""Account emails via SMTP with STARTTLS."""

import os
import smtplib
import ssl
from dataclasses import dataclass, field
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from html import escape
from typing import Protocol

from tomateto.service_kit.errors import IntegrationError

RESET_INSTRUCTION = "Nhập mã bên dưới trên màn Khôi phục mật khẩu của ToMateTo để tiếp tục."
REGISTRATION_INSTRUCTION = "Nhập mã bên dưới trên màn Đăng ký của ToMateTo để xác minh email."
OTP_EXPIRY = "Mã có hiệu lực trong 10 phút. Hãy giữ mã này cho riêng bạn."
UNREQUESTED_RESET = "Nếu bạn không yêu cầu đặt lại mật khẩu, bạn có thể bỏ qua email này."
UNREQUESTED_REGISTRATION = "Nếu bạn không yêu cầu đăng ký, bạn có thể bỏ qua email này."


def _otp_email_html(code: str, title: str, instruction: str, unrequested: str) -> str:
    return f"""<!doctype html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)} | ToMateTo</title>
</head>
<body style="margin:0;background-color:#F6F1EA;color:#231E19;font-family:Arial,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0"
    style="background-color:#F6F1EA;">
    <tr><td align="center" style="padding:24px 12px;">
      <table role="presentation" width="100%" cellspacing="0" cellpadding="0"
        style="max-width:520px;background-color:#FFFDF9;border:1px solid #E7D9CD;">
        <tr><td style="padding:18px 24px;background-color:#A52D20;color:#FFFFFF;
          font-size:24px;line-height:30px;font-weight:bold;">ToMateTo</td></tr>
        <tr><td style="padding:24px;font-size:16px;line-height:25px;">
          <h1 style="margin:0 0 12px;font-size:24px;line-height:30px;">
            {escape(title)}
          </h1>
          <p style="margin:0 0 20px;">{escape(instruction)}</p>
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
            <tr><td align="center" style="padding:14px;background-color:#F6F1EA;
              border:1px solid #E7D9CD;border-radius:8px;">
              <p style="margin:0 0 4px;font-size:14px;font-weight:bold;">Mã OTP</p>
              <p style="margin:0;color:#A52D20;font-family:monospace;font-size:34px;
                line-height:42px;letter-spacing:3px;font-weight:bold;">{escape(code)}</p>
            </td></tr>
          </table>
          <p style="margin:18px 0 0;">{OTP_EXPIRY}</p>
        </td></tr>
        <tr><td style="padding:16px 24px;border-top:1px solid #E7D9CD;color:#50443C;
          font-size:14px;line-height:21px;">
          {escape(unrequested)}
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""


class RecoveryEmail(Protocol):
    def send_registration_code(self, email: str, code: str) -> None: ...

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
        self._send_otp(
            email,
            code,
            subject="Mã khôi phục ToMateTo",
            title="Đặt lại mật khẩu",
            instruction=RESET_INSTRUCTION,
            unrequested=UNREQUESTED_RESET,
        )

    def send_registration_code(self, email: str, code: str) -> None:
        self._send_otp(
            email,
            code,
            subject="Mã xác minh đăng ký ToMateTo",
            title="Xác minh đăng ký",
            instruction=REGISTRATION_INSTRUCTION,
            unrequested=UNREQUESTED_REGISTRATION,
        )

    def _send_otp(
        self, email: str, code: str, *, subject: str, title: str, instruction: str, unrequested: str
    ) -> None:
        body = f"{instruction}\n\nMã OTP: {code}\n\n{OTP_EXPIRY}\n\n{unrequested}"
        self._send(
            email, subject, body, html_body=_otp_email_html(code, title, instruction, unrequested)
        )

    def send_password_changed(self, email: str) -> None:
        self._send(
            email, "Mật khẩu ToMateTo đã đổi", "Mật khẩu tài khoản của bạn vừa được đặt lại."
        )

    def _send(self, email: str, subject: str, body: str, *, html_body: str | None = None) -> None:
        if not self.host or not self.sender:
            raise IntegrationError("Dịch vụ email chưa được cấu hình.")
        try:
            message = EmailMessage()
            message["From"] = Address(display_name="ToMateTo", addr_spec=self.sender)
            message["To"] = Address(addr_spec=email)
            message["Subject"] = subject
            message.set_content(body)
            if html_body is not None:
                message.add_alternative(html_body, subtype="html")
            message["Content-Language"] = "vi"
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(message)
        except (OSError, MessageError, ValueError):
            raise IntegrationError("Không gửi được email khôi phục.") from None
