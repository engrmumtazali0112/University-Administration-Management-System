web: gunicorn hostel_management_system.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 120 --access-logfile - --error-logfile -
release: python manage.py migrate --noinput
