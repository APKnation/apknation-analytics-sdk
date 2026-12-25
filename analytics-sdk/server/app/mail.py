"""Account emails through SMTP (EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD) or Brevo
(BREVO_API_KEY, MAIL_FROM). Off until one of the two is set."""
import json
import logging
import os
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage

TEXT = {
    "verify": {
        "en": ("Confirm your email", "Open this link to confirm your email (valid 24 hours):\n{link}"),
        "sw": ("Hakiki email yako", "Fungua link hii kuhakiki email yako (inatumika saa 24):\n{link}"),
    },
    "reset": {
        "en": ("Reset your password", "Open this link to set a new password (valid 30 minutes):\n{link}\n\n"
               "If you did not ask for this, ignore this email."),
        "sw": ("Badilisha password yako", "Fungua link hii kuweka password mpya (inatumika dakika 30):\n{link}\n\n"
               "Kama hukuomba, puuza email hii."),
    },
    "key": {
        "en": ("Your API key", "Your API key (keep it secret, it is shown only here):\n{key}\n\n"
               "Set it as ANALYTICS_KEY on your server.\n\nDashboard: {link}\n"
               "To sign in the first time, choose \"Forgot password?\" and set your password."),
        "sw": ("API key yako", "API key yako (ifanye siri, inaonyeshwa hapa tu):\n{key}\n\n"
               "Iweke kama ANALYTICS_KEY kwenye server yako.\n\nDashboard: {link}\n"
               "Kuingia mara ya kwanza, bofya \"Umesahau password?\" kisha weka password yako."),
    },
    "have_account": {
        "en": ("You already have an account", "A key was requested for this email, which already has an account.\n"
               "Sign in to create a new key: {link}"),
        "sw": ("Tayari una akaunti", "Key imeombwa kwa email hii, ambayo tayari ina akaunti.\n"
               "Ingia kutengeneza key mpya: {link}"),
    },
}


def _smtp() -> bool:
    return all(os.environ.get(k) for k in ("EMAIL_HOST", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD"))


def enabled() -> bool:
    return _smtp() or bool(os.environ.get("BREVO_API_KEY") and os.environ.get("MAIL_FROM"))


def send(to: str, kind: str, token: str, lang: str = "en") -> bool:
    """Never raises; False if the email could not be handed over."""
    # The address comes from settings, never from the request, so links cannot be redirected.
    base = os.environ.get("PUBLIC_URL", "http://localhost:8000").rstrip("/")
    subject, text = TEXT[kind]["sw" if lang == "sw" else "en"]
    # Link tokens sit after "#", so they do not reach server or proxy logs.
    link = f"{base}/#{kind}={token}" if kind in ("verify", "reset") else base
    content = text.format(link=link, key=token)
    try:
        (_send_smtp if _smtp() else _send_brevo)(to, subject, content)
        return True
    except (OSError, ValueError) as error:  # smtplib errors are OSErrors
        logging.getLogger(__name__).warning("Email was not sent: %s", error)
        return False


def _send_smtp(to: str, subject: str, content: str) -> None:
    host, port = os.environ["EMAIL_HOST"], int(os.environ.get("EMAIL_PORT") or 587)
    message = EmailMessage()
    message["Subject"], message["To"] = subject, to
    message["From"] = os.environ.get("MAIL_FROM") or os.environ.get("DEFAULT_FROM_EMAIL") or os.environ["EMAIL_HOST_USER"]
    message.set_content(content)
    context = ssl.create_default_context()
    implicit = port == 465
    server = smtplib.SMTP_SSL(host, port, timeout=15, context=context) if implicit else smtplib.SMTP(host, port, timeout=15)
    with server:
        if not implicit:
            server.starttls(context=context)  # the password is never sent unencrypted
        password = os.environ["EMAIL_HOST_PASSWORD"]
        # Google shows app passwords in groups of four; the spaces are not part of them.
        server.login(os.environ["EMAIL_HOST_USER"], password.replace(" ", "") if host == "smtp.gmail.com" else password)
        server.send_message(message)


def _send_brevo(to: str, subject: str, content: str) -> None:
    body = {"sender": {"email": os.environ.get("MAIL_FROM"), "name": "Analytics"}, "to": [{"email": to}],
            "subject": subject, "textContent": content}
    request = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email", json.dumps(body).encode(),
        {"api-key": os.environ.get("BREVO_API_KEY", ""), "content-type": "application/json", "user-agent": "analytics-sdk/0.1"})
    urllib.request.urlopen(request, timeout=15).close()
