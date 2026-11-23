"""Reference/tracking number generation utilities."""

import secrets
import string


def generate_reference(prefix: str = "D3Z") -> str:
    alphabet = string.ascii_uppercase + string.digits
    suffix = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"{prefix}-{suffix}"


def generate_tracking_number() -> str:
    return generate_reference("D3Z")
