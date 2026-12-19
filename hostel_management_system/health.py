"""GET /healthz/ - used by Railway's deploy health check.

Returns 200 only when the database answers and every migration is applied, so a deploy
whose migrations did not run (or whose DATABASE_URL is wrong) fails loudly in Railway's
deploy logs instead of going live and answering logins with a 500.
"""
import logging

from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse

logger = logging.getLogger("uniadmin.health")


def healthz(request):
    connection = connections[DEFAULT_DB_ALIAS]
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except Exception as exc:  # database unreachable, bad credentials, ...
        logger.error("Health check: database error (%s): %s", connection.vendor, exc)
        return JsonResponse({"status": "error", "database": connection.vendor,
                             "detail": "database unavailable"}, status=503)
    if pending:
        names = [f"{m.app_label}.{m.name}" for m, _ in pending]
        logger.error("Health check: %d unapplied migrations, first: %s. Run `python manage.py migrate`.",
                     len(names), names[0])
        return JsonResponse({"status": "error", "database": connection.vendor,
                             "unapplied_migrations": len(names)}, status=503)
    return JsonResponse({"status": "ok", "database": connection.vendor})
