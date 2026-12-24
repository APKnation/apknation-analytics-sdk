"""Account emails through Brevo. Off until BREVO_API_KEY and MAIL_FROM are set."""
import json
import logging
import os
import urllib.request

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
}


def enabled() -> bool:
    return bool(os.environ.get("BREVO_API_KEY") and os.environ.get("MAIL_FROM"))


def send(to: str, kind: str, token: str, lang: str = "en") -> None:
    """Never raises: the user can ask for the email again."""
    # The address comes from settings, never from the request, so links cannot be redirected.
    base = os.environ.get("PUBLIC_URL", "http://localhost:8000").rstrip("/")
    subject, text = TEXT[kind]["sw" if lang == "sw" else "en"]
    # The token sits after "#", so it does not reach server or proxy logs.
    body = {"sender": {"email": os.environ.get("MAIL_FROM"), "name": "Analytics"}, "to": [{"email": to}],
            "subject": subject, "textContent": text.format(link=f"{base}/#{kind}={token}")}
    request = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email", json.dumps(body).encode(),
        {"api-key": os.environ.get("BREVO_API_KEY", ""), "content-type": "application/json", "user-agent": "analytics-sdk/0.1"})
    try:
        urllib.request.urlopen(request, timeout=15).close()
    except OSError as error:
        logging.getLogger(__name__).warning("Email was not sent: %s", error)
