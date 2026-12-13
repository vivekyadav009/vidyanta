"""Route blueprints registration package for Scholara."""

from routes.auth_routes import auth_bp
from routes.pyq_routes import pyq_bp
from routes.paper_generator_routes import paper_bp
from routes.ai_routes import ai_bp
from routes.timetable_routes import timetable_bp
from routes.task_routes import task_bp
from routes.analytics_routes import analytics_bp
from routes.admin_routes import admin_bp
from routes.syllabus_routes import syllabus_bp


def register_blueprints(app) -> None:
    """Register all API blueprints with the Flask app."""
    app.register_blueprint(auth_bp)
    app.register_blueprint(pyq_bp)
    app.register_blueprint(paper_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(timetable_bp)
    app.register_blueprint(task_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(syllabus_bp)
