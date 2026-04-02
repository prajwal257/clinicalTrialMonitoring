"""
scripts/mailer.py
──────────────────
Sends the HTML newsletter via Gmail SMTP.

Setup (one-time):
  1. Go to your Google Account → Security → App Passwords
  2. Generate an App Password for "Mail"
  3. Set these env vars (or fill SENDER_EMAIL / SENDER_APP_PASSWORD below):

     On Windows:
       $env:NEWSLETTER_SENDER_EMAIL="you@gmail.com"
       $env:NEWSLETTER_SENDER_PASSWORD="xxxx xxxx xxxx xxxx"

     On Linux/Mac:
       export NEWSLETTER_SENDER_EMAIL="you@gmail.com"
       export NEWSLETTER_SENDER_PASSWORD="xxxx xxxx xxxx xxxx"

  Note: App Passwords only work if 2-Step Verification is ON for your account.
"""

import smtplib
import os
from email.mime.multipart import MIMEMultipart
from email.mime.text      import MIMEText
from datetime             import datetime, timezone

# ── Sender config — set via env vars, never hardcode credentials ───────────────
SENDER_EMAIL    = os.getenv("NEWSLETTER_SENDER_EMAIL", "")
SENDER_PASSWORD = os.getenv("NEWSLETTER_SENDER_PASSWORD", "")   # Gmail App Password

# ── Recipients — add your name/email here ─────────────────────────────────────
RECIPIENTS = [
    {"name": "Prajwal", "email": "your_email@gmail.com"},   # ← replace with your email
    # {"name": "Another Person", "email": "another@example.com"},
]

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587


def _validate_config():
    """Raise early with a clear message if credentials aren't set."""
    if not SENDER_EMAIL:
        raise ValueError(
            "NEWSLETTER_SENDER_EMAIL env var not set.\n"
            "Run: $env:NEWSLETTER_SENDER_EMAIL='you@gmail.com' (PowerShell)"
        )
    if not SENDER_PASSWORD:
        raise ValueError(
            "NEWSLETTER_SENDER_PASSWORD env var not set.\n"
            "Set your Gmail App Password. See scripts/mailer.py docstring."
        )
    if not RECIPIENTS:
        raise ValueError("RECIPIENTS list is empty. Add at least one recipient.")


def _build_message(recipient: dict, html_body: str, subject: str) -> MIMEMultipart:
    """Construct a MIME email for one recipient."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = f"Clinical Trials Monitor <{SENDER_EMAIL}>"
    msg["To"]      = f"{recipient['name']} <{recipient['email']}>"

    # Plain text fallback (for clients that don't render HTML)
    plain_text = (
        "Your email client doesn't support HTML. "
        "Please view this email in a modern client.\n\n"
        "Visit https://clinicaltrials.gov for the latest trial updates."
    )
    msg.attach(MIMEText(plain_text, "plain"))
    msg.attach(MIMEText(html_body,  "html"))
    return msg


def send_newsletter(html_body: str, date_str: str = None) -> dict:
    """
    Sends the HTML newsletter to all recipients in RECIPIENTS.

    Args:
        html_body:  Complete HTML string from html_builder.build_newsletter_html()
        date_str:   Date label for the email subject (defaults to today)

    Returns:
        {
            "sent":   ["email1", "email2"],
            "failed": ["email3"],
            "total":  3
        }
    """
    _validate_config()

    if not date_str:
        date_str = datetime.now(timezone.utc).strftime("%B %d, %Y")

    subject = f"🔬 Clinical Trials Digest — {date_str}"
    results = {"sent": [], "failed": [], "total": len(RECIPIENTS)}

    print(f"\n[mailer] Connecting to {SMTP_HOST}:{SMTP_PORT}...")

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.login(SENDER_EMAIL, SENDER_PASSWORD)
            print(f"[mailer] Authenticated as {SENDER_EMAIL}")

            for recipient in RECIPIENTS:
                try:
                    msg = _build_message(recipient, html_body, subject)
                    server.sendmail(
                        SENDER_EMAIL,
                        recipient["email"],
                        msg.as_string()
                    )
                    results["sent"].append(recipient["email"])
                    print(f"  ✓ Sent to {recipient['name']} <{recipient['email']}>")

                except smtplib.SMTPException as e:
                    results["failed"].append(recipient["email"])
                    print(f"  ✗ Failed for {recipient['email']}: {e}")

    except smtplib.SMTPAuthenticationError:
        raise RuntimeError(
            "Gmail authentication failed.\n"
            "Make sure you're using an App Password (not your regular password).\n"
            "Generate one at: https://myaccount.google.com/apppasswords"
        )
    except ConnectionRefusedError:
        raise RuntimeError(
            f"Could not connect to {SMTP_HOST}:{SMTP_PORT}. Check your network."
        )

    print(f"\n[mailer] Done. {len(results['sent'])}/{results['total']} emails sent.")
    return results


def save_html_preview(html_body: str, path: str = "newsletter_preview.html"):
    """
    Saves the HTML to a local file so you can preview it in a browser
    before sending. Call this during development.
    """
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_body)
    print(f"[mailer] Preview saved to: {path}")
    print(f"         Open with: start {path}  (Windows) or open {path}  (Mac)")