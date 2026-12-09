"""Certificates: issue on pass, serialise, verify publicly and render as PDF."""
from __future__ import annotations

import io
import json
import secrets
from typing import Any, Optional

from sqlmodel import Session, select

from ..config import settings
from ..models import Certificate, RoleplaySession, Scenario, User, utcnow
from . import scoring

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I


def _r(x: float) -> int:
    """Round half up, like the web app (Python's round() rounds 72.5 down to 72)."""
    return int(float(x) + 0.5)


def new_code() -> str:
    """Unguessable, human-friendly verification code (≈ 80 bits)."""
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(16))
    return "AALAI-" + "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def verify_url(code: str, base: Optional[str] = None) -> str:
    return f"{(settings.public_base_url or base or '').rstrip('/')}/verify/{code}"


def issue_if_passed(db: Session, rs: RoleplaySession, evaluation: dict[str, Any]) -> Optional[tuple[Certificate, str]]:
    """Issue (or upgrade) the learner's certificate for this scenario when the session passed.

    Returns (certificate, "issued" | "upgraded") or None when nothing changed. Does not commit.
    """
    sc = evaluation.get("scoring") or {}
    if not sc.get("passed") or rs.overall_score is None:
        return None
    comps = evaluation.get("competencies") or {}
    cert = db.exec(select(Certificate).where(Certificate.user_id == rs.user_id,
                                             Certificate.scenario_id == rs.scenario_id)).first()
    if cert and not cert.revoked and cert.score >= rs.overall_score:
        return None
    action = "issued" if cert is None or cert.revoked else "upgraded"
    if cert is None:
        cert = Certificate(code=new_code(), user_id=rs.user_id, scenario_id=rs.scenario_id, session_id=rs.id,
                           score=rs.overall_score, level=sc.get("level") or scoring.level_for(rs.overall_score))
    if cert.revoked:  # a fresh pass after revocation gets a new code
        cert.code, cert.revoked, cert.revoked_reason, cert.issued_at = new_code(), False, "", utcnow()
    cert.session_id, cert.score = rs.id, round(rs.overall_score, 1)
    cert.level = sc.get("level") or scoring.level_for(rs.overall_score)
    cert.pass_mark = int(sc.get("pass_mark") or scoring.DEFAULT_PASS_MARK)
    cert.competencies_json = json.dumps(comps)
    cert.updated_at = utcnow()
    db.add(cert)
    return cert, action


def cert_out(c: Certificate, user: Optional[User], scenario: Optional[Scenario], base: str = "",
             public: bool = False) -> dict[str, Any]:
    """Serialise. The public form (verification page) leaves out internal ids and competency detail."""
    comps = json.loads(c.competencies_json or "{}")
    d: dict[str, Any] = {
        "code": c.code, "learner_name": user.name if user else "", "scenario_title": scenario.title if scenario else "",
        "category": scenario.category if scenario else "", "score": c.score, "level": c.level, "pass_mark": c.pass_mark,
        "issued_at": c.issued_at.isoformat(), "updated_at": c.updated_at.isoformat(),
        "status": "revoked" if c.revoked else "valid", "issuer": settings.org_name,
        "verify_url": verify_url(c.code, base),
    }
    if not public:
        d.update({"id": c.id, "user_id": c.user_id, "scenario_id": c.scenario_id, "session_id": c.session_id,
                  "team": user.team if user else "", "revoked_reason": c.revoked_reason,
                  "competencies": {k: {"label": scoring.COMPETENCIES[k]["label"], "score": v}
                                   for k, v in comps.items() if k in scoring.COMPETENCIES}})
    return d


def render_pdf(data: dict[str, Any]) -> bytes:
    """A landscape A4 certificate with a QR code that links to the public verification page."""
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    regular, bold = "Helvetica", "Helvetica-Bold"
    name_font = bold
    if settings.cert_font_path:
        try:
            pdfmetrics.registerFont(TTFont("CertName", settings.cert_font_path))
            name_font = "CertName"
        except Exception:  # noqa: BLE001  (fall back to Helvetica)
            pass

    brand, ink, muted = HexColor("#5b4bff"), HexColor("#171a2b"), HexColor("#6b7088")
    W, H = landscape(A4)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle(f"Certificate {data['code']}")
    c.setAuthor(data["issuer"])

    c.setStrokeColor(brand); c.setLineWidth(6); c.rect(24, 24, W - 48, H - 48)
    c.setLineWidth(1); c.rect(36, 36, W - 72, H - 72)

    c.setFillColor(brand); c.setFont(bold, 16); c.drawCentredString(W / 2, H - 90, f"{data['issuer'].upper()}  ·  ROLEPLAY ACADEMY")
    c.setFillColor(ink); c.setFont(bold, 36); c.drawCentredString(W / 2, H - 150, "Certificate of Achievement")
    c.setFillColor(muted); c.setFont(regular, 14); c.drawCentredString(W / 2, H - 190, "This certifies that")
    c.setFillColor(ink); c.setFont(name_font, 32); c.drawCentredString(W / 2, H - 235, data["learner_name"] or "—")
    c.setFillColor(muted); c.setFont(regular, 14)
    c.drawCentredString(W / 2, H - 275, "has successfully completed the AI roleplay simulation")
    c.setFillColor(ink); c.setFont(bold, 20); c.drawCentredString(W / 2, H - 308, data["scenario_title"][:80])
    c.setFillColor(brand); c.setFont(bold, 16)
    c.drawCentredString(W / 2, H - 345, f"Score {_r(data['score'])}/100   ·   Level: {data['level']}   ·   Pass mark {data['pass_mark']}")

    comps = data.get("competencies") or {}
    if comps:
        top = sorted(comps.values(), key=lambda v: -(v["score"] or 0))[:4]
        c.setFillColor(muted); c.setFont(regular, 11)
        c.drawCentredString(W / 2, H - 372, "Strongest skills: " + "  ·  ".join(f"{v['label']} {_r(v['score'])}" for v in top))

    issued = data["updated_at"][:10]
    c.setFillColor(ink); c.setFont(regular, 11)
    c.drawString(70, 95, f"Issued: {issued}")
    c.drawString(70, 78, f"Certificate ID: {data['code']}")
    c.setFillColor(muted); c.drawString(70, 61, f"Verify at {data['verify_url']}"[:110])
    if data["status"] == "revoked":
        c.setFillColor(HexColor("#ef4444")); c.setFont(bold, 48)
        c.saveState(); c.translate(W / 2, H / 2); c.rotate(20); c.drawCentredString(0, 0, "REVOKED"); c.restoreState()

    if data["verify_url"].startswith("http"):
        qr = QrCodeWidget(data["verify_url"])
        x0, y0, x1, y1 = qr.getBounds()
        size = 92
        d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
        d.add(qr)
        renderPDF.draw(d, c, W - 70 - size, 52)

    c.showPage()
    c.save()
    return buf.getvalue()
