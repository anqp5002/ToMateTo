from unittest.mock import patch

import pytest

from tomateto.integration.recovery_email import SmtpRecoveryEmail


@pytest.mark.parametrize(
    ("method", "subject", "title", "instruction", "unrequested"),
    [
        (
            "send_reset_code",
            "Mã khôi phục ToMateTo",
            "Đặt lại mật khẩu",
            "màn Khôi phục mật khẩu",
            "không yêu cầu đặt lại mật khẩu",
        ),
        (
            "send_registration_code",
            "Mã xác minh đăng ký ToMateTo",
            "Xác minh đăng ký",
            "màn Đăng ký",
            "không yêu cầu đăng ký",
        ),
    ],
)
def test_otp_email_includes_matching_html_and_plain_text(
    method: str, subject: str, title: str, instruction: str, unrequested: str
) -> None:
    adapter = SmtpRecoveryEmail("smtp.example.test", "sender@example.test")
    with patch("tomateto.integration.recovery_email.smtplib.SMTP") as smtp:
        client = smtp.return_value.__enter__.return_value
        getattr(adapter, method)("recipient@example.test", "084271")
        client.starttls.assert_called_once()
        message = client.send_message.call_args.args[0]

    assert message["Subject"] == subject
    assert message["Content-Language"] == "vi"
    assert message["From"].addresses[0].display_name == "ToMateTo"
    assert message["To"].addresses[0].addr_spec == "recipient@example.test"
    plain, html = message.iter_parts()
    assert plain.get_content_type() == "text/plain"
    assert html.get_content_type() == "text/html"
    assert "Mã OTP: 084271" in plain.get_content()
    assert all(text in html.get_content() for text in ("#A52D20", 'lang="vi"', title))
    for part in (plain, html):
        content = part.get_content()
        assert all(text in content for text in ("084271", "10 phút", instruction, unrequested))
