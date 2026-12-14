"""Flask route blueprints for Journal Sync."""

from backend.routes.health import health_bp
from backend.routes.history import history_bp
from backend.routes.upload import upload_bp

__all__ = ["health_bp", "history_bp", "upload_bp"]
