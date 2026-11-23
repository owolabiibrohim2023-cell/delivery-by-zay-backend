"""Health check endpoint."""

from fastapi import APIRouter

from app.config import settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    """GET /api/health — expected response:
    {"status":"ok","service":"D3Z Logistics API"}
    """
    return {"status": "ok", "service": "D3Z Logistics API"}


@router.get("/info")
def info():
    """Public service metadata (no secrets)."""
    return {
        "service": settings.app_name,
        "env": settings.env,
        "payments_enabled": settings.payments_enabled,
        "email_configured": bool(settings.smtp_host),
    }
