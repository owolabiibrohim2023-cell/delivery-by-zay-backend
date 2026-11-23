"""D3Z SQLAlchemy models (PostgreSQL schema preparation).

Import all model modules here so Alembic autogenerate sees the full schema.
"""

from app.models.user import User
from app.models.customer import Customer
from app.models.shipment import Shipment
from app.models.tracking_event import TrackingEvent
from app.models.booking import Booking
from app.models.quotation import Quotation
from app.models.notification import Notification
from app.models.payment import Payment
from app.models.destination import Destination
from app.models.dropoff_location import DropoffLocation
from app.models.audit_log import AuditLog

__all__ = [
    "User",
    "Customer",
    "Shipment",
    "TrackingEvent",
    "Booking",
    "Quotation",
    "Notification",
    "Payment",
    "Destination",
    "DropoffLocation",
    "AuditLog",
]
