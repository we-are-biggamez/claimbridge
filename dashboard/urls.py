from django.urls import path

from . import views

app_name = "dashboard"  # namespace: {% url 'dashboard:<name>' %}

urlpatterns = [
    path("", views.home, name="home"),  # /dashboard/ -> manufacturer or retailer home
    path("reports/", views.reports, name="reports"),  # /dashboard/reports/ -> sales reports (manufacturer)
]
