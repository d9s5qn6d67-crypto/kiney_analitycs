from telegram.ext import Application


def register(app: Application) -> None:
    from kiney_bot.scenarios.admin.admin_commands import register_handlers
    register_handlers(app)

    from kiney_bot.scenarios.admin.manager_auth import register as register_manager_auth
    register_manager_auth(app)

    from kiney_bot.scenarios.admin.logout import register as reg_logout
    reg_logout(app)

    from kiney_bot.scenarios.admin.audit import register as register_audit
    register_audit(app)
