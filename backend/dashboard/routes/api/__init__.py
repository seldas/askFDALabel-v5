"""Dashboard API blueprint package split by domain (each module <= 500 lines)."""
from flask import Blueprint

api_bp = Blueprint('api', __name__)

# Register all domain route modules onto api_bp
from . import history_deep_dive  # noqa: E402, F401
from . import meddra  # noqa: E402, F401
from . import faers  # noqa: E402, F401
from . import ai_examine  # noqa: E402, F401
from . import annotations_history  # noqa: E402, F401
from . import favorites  # noqa: E402, F401
from . import projects_labelings  # noqa: E402, F401
from . import ae_reports  # noqa: E402, F401
from . import toxicity  # noqa: E402, F401
from . import pv_profile  # noqa: E402, F401
from . import tasks_admin  # noqa: E402, F401

__all__ = ['api_bp']
