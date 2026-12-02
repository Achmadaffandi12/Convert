def register_blueprints(app):
    from .dashboard import dashboard_bp
    from .upload import upload_bp
    from .mapping import mapping_bp
    from .preview import preview_bp
    from .profiles import profiles_bp
    from .history import history_bp
    from .settings import settings_bp

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(mapping_bp)
    app.register_blueprint(preview_bp)
    app.register_blueprint(profiles_bp)
    app.register_blueprint(history_bp)
    app.register_blueprint(settings_bp)
