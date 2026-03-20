"""Root URL configuration for ServiceBot AI."""

from django.urls import path, include

urlpatterns = [
    path('', include('api.urls')),
]
