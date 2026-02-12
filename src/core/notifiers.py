"""Email digest sender via SMTP."""
from __future__ import annotations

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from jinja2 import Template

from src.core.config import settings

logger = logging.getLogger(__name__)

DIGEST_HTML_TEMPLATE = Template("""\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 0; padding: 20px; background: #f5f5f5; }
  .container { max-width: 700px; margin: 0 auto; background: #fff; border-radius: 8px; padding: 24px; }
  h1 { color: #1a1a2e; font-size: 22px; border-bottom: 2px solid #e94560; padding-bottom: 8px; }
  h2 { color: #16213e; font-size: 18px; margin-top: 28px; }
  .cluster { border-left: 3px solid #e94560; padding: 12px 16px; margin: 16px 0; background: #fafafa; border-radius: 0 4px 4px 0; }
  .cluster.maybe { border-left-color: #f5a623; }
  .headline { font-weight: 600; font-size: 16px; color: #1a1a2e; margin-bottom: 4px; }
  .meta { font-size: 13px; color: #666; margin-bottom: 8px; }
  .tag { display: inline-block; background: #e8e8ff; color: #333; font-size: 11px; padding: 2px 8px; border-radius: 12px; margin: 2px 2px; }
  .bullets { padding-left: 20px; margin: 8px 0; }
  .bullets li { margin-bottom: 4px; font-size: 14px; }
  .why { font-size: 14px; color: #444; font-style: italic; margin-top: 8px; }
  .link { font-size: 13px; margin-top: 6px; }
  .link a { color: #e94560; }
  .footer { margin-top: 32px; font-size: 12px; color: #999; text-align: center; }
  .section-label { background: #e94560; color: #fff; padding: 2px 10px; border-radius: 4px; font-size: 12px; display: inline-block; margin-bottom: 4px; }
  .section-label.maybe { background: #f5a623; }
  .empty { text-align: center; color: #999; padding: 40px 0; font-size: 16px; }
</style>
</head>
<body>
<div class="container">
  <h1>{{ title }}</h1>
  <p style="font-size: 14px; color: #555;">{{ subtitle }}</p>

  {% if relevant_clusters %}
  <h2><span class="section-label">RELEVANT</span></h2>
  {% for c in relevant_clusters %}
  <div class="cluster">
    <div class="headline">{{ c.headline or c.title }}</div>
    <div class="meta">
      {{ c.sources_display }} &middot; {{ c.doc_type or '' }} &middot; {{ c.date_display }}
    </div>
    {% if c.tags %}
    <div>{% for tag in c.tags %}<span class="tag">{{ tag }}</span>{% endfor %}</div>
    {% endif %}
    {% if c.summary_bullets %}
    <ul class="bullets">
      {% for b in c.summary_bullets %}<li>{{ b }}</li>{% endfor %}
    </ul>
    {% endif %}
    {% if c.why_it_matters %}
    <div class="why">{{ c.why_it_matters }}</div>
    {% endif %}
    <div class="link"><a href="{{ c.url }}">Ver documento &rarr;</a></div>
  </div>
  {% endfor %}
  {% endif %}

  {% if maybe_clusters %}
  <h2><span class="section-label maybe">MAYBE</span></h2>
  {% for c in maybe_clusters %}
  <div class="cluster maybe">
    <div class="headline">{{ c.headline or c.title }}</div>
    <div class="meta">
      {{ c.sources_display }} &middot; {{ c.doc_type or '' }} &middot; {{ c.date_display }}
    </div>
    {% if c.summary_bullets %}
    <ul class="bullets">
      {% for b in c.summary_bullets %}<li>{{ b }}</li>{% endfor %}
    </ul>
    {% endif %}
    <div class="link"><a href="{{ c.url }}">Ver documento &rarr;</a></div>
  </div>
  {% endfor %}
  {% endif %}

  {% if not relevant_clusters and not maybe_clusters %}
  <div class="empty">No hay novedades en este periodo.</div>
  {% endif %}

  <div class="footer">
    NIUBOX Intel &middot; Generado automáticamente &middot; <a href="{{ dashboard_url }}">Ver dashboard</a>
  </div>
</div>
</body>
</html>
""")

EMPTY_DIGEST_HTML = """\
<!DOCTYPE html>
<html><body style="font-family: sans-serif; padding: 20px;">
<h2>NIUBOX Intel – Sin novedades</h2>
<p>No se encontraron documentos nuevos relevantes en este periodo.</p>
</body></html>
"""


def send_digest(
    digest_type: str,
    relevant_clusters: list[dict],
    maybe_clusters: list[dict] | None = None,
    recipients: list[str] | None = None,
    dashboard_url: str = "",
) -> bool:
    """Build and send an HTML email digest.

    Returns True if sent successfully.
    """
    if not recipients:
        if digest_type == "media":
            recipients = settings.notifications.media_recipients
        else:
            recipients = settings.notifications.regulatory_recipients

    recipients = [r.strip() for r in recipients if r.strip()]
    if not recipients:
        logger.warning("No recipients configured for %s digest", digest_type)
        return False

    has_content = bool(relevant_clusters) or bool(maybe_clusters)
    if not has_content and not settings.notifications.send_empty_digest:
        logger.info("No new items for %s digest; skipping send", digest_type)
        return False

    # Build HTML
    if not has_content:
        html = EMPTY_DIGEST_HTML
        subject = f"NIUBOX Intel – {digest_type.capitalize()} – Sin novedades"
    else:
        maybe = maybe_clusters if settings.notifications.include_maybe else []
        title_map = {"media": "Monitoreo de Medios", "regulatory": "Monitoreo Regulatorio", "daily_recap": "Resumen Diario"}
        html = DIGEST_HTML_TEMPLATE.render(
            title=f"NIUBOX Intel – {title_map.get(digest_type, digest_type.capitalize())}",
            subtitle=f"Nuevos documentos relevantes",
            relevant_clusters=relevant_clusters,
            maybe_clusters=maybe,
            dashboard_url=dashboard_url or "https://your-org.github.io/Niubox/",
        )
        count = len(relevant_clusters) + len(maybe or [])
        subject = f"NIUBOX Intel – {title_map.get(digest_type, digest_type)} – {count} novedades"

    return _send_email(subject, html, recipients)


def send_admin_alert(subject: str, body_text: str) -> bool:
    """Send a plain-text admin alert email."""
    recipients = [r.strip() for r in settings.notifications.admin_recipients if r.strip()]
    if not recipients:
        return False
    html = f"<html><body><pre>{body_text}</pre></body></html>"
    return _send_email(f"[NIUBOX Admin] {subject}", html, recipients)


def _send_email(subject: str, html: str, recipients: list[str]) -> bool:
    """Send an email via SMTP."""
    cfg = settings.smtp
    if not cfg.host or not cfg.from_address:
        logger.error("SMTP not configured; cannot send email")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = cfg.from_address
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(html, "html"))

    try:
        if cfg.use_tls:
            server = smtplib.SMTP(cfg.host, cfg.port, timeout=30)
            server.ehlo()
            server.starttls()
        else:
            server = smtplib.SMTP(cfg.host, cfg.port, timeout=30)
            server.ehlo()

        if cfg.user and cfg.password:
            server.login(cfg.user, cfg.password)

        server.sendmail(cfg.from_address, recipients, msg.as_string())
        server.quit()
        logger.info("Email sent: %s → %s", subject, recipients)
        return True
    except Exception:
        logger.exception("Failed to send email: %s", subject)
        return False
