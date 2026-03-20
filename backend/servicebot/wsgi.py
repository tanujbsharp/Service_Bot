"""WSGI config for ServiceBot AI."""

import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'servicebot.settings')
application = get_wsgi_application()
