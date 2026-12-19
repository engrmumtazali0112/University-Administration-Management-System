"""
Deployment safety: health check, database URL handling and a login page that survives a
database that isn't ready yet.

Run with:  python manage.py test hostel
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from django.db import OperationalError
from django.test import TestCase
from django.urls import reverse

BASE_DIR = Path(__file__).resolve().parent.parent


def settings_with(env):
    """Load settings in a fresh interpreter with the given environment; return the DB config."""
    code = ("import json, django; from django.conf import settings; "
            "db = settings.DATABASES['default']; "
            "print(json.dumps({'engine': db['ENGINE'], 'host': db.get('HOST', ''), "
            "'options': db.get('OPTIONS', {}), 'hosts': settings.ALLOWED_HOSTS, "
            "'csrf': settings.CSRF_TRUSTED_ORIGINS}))")
    clean = {k: v for k, v in os.environ.items()
             if k not in ('DATABASE_URL', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS', 'DATABASE_SSL_REQUIRE')}
    clean.update(env, DJANGO_SETTINGS_MODULE='hostel_management_system.settings')
    out = subprocess.run([sys.executable, '-c', code], cwd=BASE_DIR, env=clean,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


class DatabaseUrlTests(TestCase):
    def test_railway_internal_postgres_has_no_ssl(self):
        cfg = settings_with({'DATABASE_URL': 'postgresql://postgres:pw@postgres.railway.internal:5432/railway'})
        self.assertEqual(cfg['engine'], 'django.db.backends.postgresql')
        self.assertEqual(cfg['host'], 'postgres.railway.internal')
        self.assertNotIn('sslmode', cfg['options'])

    def test_public_postgres_requires_ssl(self):
        cfg = settings_with({'DATABASE_URL': 'postgres://u:pw@roundhouse.proxy.rlwy.net:41234/railway'})
        self.assertEqual(cfg['options'].get('sslmode'), 'require')

    def test_no_database_url_uses_sqlite(self):
        self.assertEqual(settings_with({})['engine'], 'django.db.backends.sqlite3')

    def test_hosts_and_origins_are_cleaned(self):
        cfg = settings_with({'ALLOWED_HOSTS': ' https://example.org/ , ,api.example.org',
                             'CSRF_TRUSTED_ORIGINS': 'example.org/,https://api.example.org/'})
        self.assertIn('example.org', cfg['hosts'])
        self.assertIn('api.example.org', cfg['hosts'])
        self.assertIn('.railway.app', cfg['hosts'])
        self.assertIn('https://example.org', cfg['csrf'])
        self.assertIn('https://api.example.org', cfg['csrf'])
        self.assertFalse(any(o.endswith('/') for o in cfg['csrf']))


class HealthAndLoginTests(TestCase):
    def test_healthz_ok_when_migrated(self):
        response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')

    def test_healthz_fails_when_migrations_are_pending(self):
        fake = mock.Mock()
        fake.migration_plan.return_value = [(mock.Mock(app_label='hostel', name='0999_x'), False)]
        with mock.patch('hostel_management_system.health.MigrationExecutor', return_value=fake):
            response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['unapplied_migrations'], 1)

    def test_login_page_renders_with_no_data(self):
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)

    def test_login_post_with_database_down_shows_message_not_500(self):
        with mock.patch('hostel.views.authenticate', side_effect=OperationalError('no such table: auth_user')):
            response = self.client.post(reverse('login'), {'username': 'x', 'password': 'y', 'login_type': 'student'})
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "database isn", status_code=503)

    def test_login_with_unknown_user_is_a_normal_error(self):
        response = self.client.post(reverse('login'), {'username': 'nobody', 'password': 'wrong', 'login_type': 'student'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid username or password.')
