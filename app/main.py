"""DBZ Logistics API — FastAPI application entrypoint.



Phase status:
  • /api/health                 — implemented
  • /api/auth/*                 — implemented (JWT, bcrypt, roles)
  • shipments / bookings /      — implemented (PostgreSQL via SQLAlchemy)
    quotes / notifications
  • /api/payments/*             — implemented (Paystack initialize, verify,
                                  signed webhook, admin records)
  • carriers                    — prepared, disabled until credentials exist
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import Base, engine
from app.middleware.rate_limit import RateLimitMiddleware
from app.routers import admin, auth, bookings, health, notifications, payments, quotations, shipments

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("d3z")

app = FastAPI(
    title=settings.app_name,
    version="1.1.0",
    description="Backend for the D3Z – Delivered by Zay international logistics platform.",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://192.168.252.240:5173",
        "https://delivery-by-zay.vercel.app/",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],

  
)
app.add_middleware(RateLimitMiddleware)

API_PREFIX = "/api"
app.include_router(health.router, prefix=API_PREFIX)
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(shipments.router, prefix=API_PREFIX)
app.include_router(bookings.router, prefix=API_PREFIX)
app.include_router(quotations.router, prefix=API_PREFIX)
app.include_router(notifications.router, prefix=API_PREFIX)
app.include_router(payments.router, prefix=API_PREFIX)
app.include_router(admin.router, prefix=API_PREFIX)


@app.on_event("startup")
def on_startup() -> None:
    """Create tables when running without Alembic (dev convenience).

    In production, run Alembic migrations instead:
        alembic upgrade head
    """
    if not settings.is_production:
        Base.metadata.create_all(bind=engine)
        logger.info("Development tables created.")


@app.get("/")
def root():
    return {
        "service": settings.app_name,
        "docs": "/api/docs",
        "health": "/api/health",
    }
