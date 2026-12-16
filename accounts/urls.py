"""URL routes for accounts (registration, login, password reset, profile, partnerships)."""

from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register_choice, name="register_choice"),
    path("register/<str:role>/", views.register, name="register"),
    path("register-complete/", views.register_done, name="register_done"),
    path("verify/<str:uidb64>/<str:token>/", views.verify_email, name="verify_email"),
    path("verify/resend/", views.resend_verification, name="resend_verification"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("settings/", views.profile, name="profile"),
    path("settings/password/", views.password_change, name="password_change"),

    # Password reset uses Django's built-in, well-tested views with our own templates.
    path("password-reset/", auth_views.PasswordResetView.as_view(
        template_name="accounts/password_reset.html",
        email_template_name="accounts/email/password_reset.txt",
        subject_template_name="accounts/email/password_reset_subject.txt",
        success_url=reverse_lazy("accounts:password_reset_done")), name="password_reset"),
    path("password-reset/sent/", auth_views.PasswordResetDoneView.as_view(
        template_name="accounts/password_reset_done.html"), name="password_reset_done"),
    path("password-reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="accounts/password_reset_confirm.html",
        success_url=reverse_lazy("accounts:password_reset_complete")), name="password_reset_confirm"),
    path("password-reset/complete/", auth_views.PasswordResetCompleteView.as_view(
        template_name="accounts/password_reset_complete.html"), name="password_reset_complete"),

    # Manufacturer side of partnerships
    path("partners/", views.partner_list, name="partner_list"),
    path("partners/<int:pk>/", views.partner_detail, name="partner_detail"),
    path("partners/<int:pk>/respond/", views.partner_respond, name="partner_respond"),
    path("partners/<int:pk>/revoke/", views.partner_revoke, name="partner_revoke"),

    # Retailer side
    path("manufacturers/", views.discover, name="discover"),
    path("manufacturers/<int:manufacturer_id>/request/", views.partnership_request, name="partnership_request"),
    path("connections/", views.connection_list, name="connection_list"),
    path("connections/<int:pk>/withdraw/", views.connection_withdraw, name="connection_withdraw"),
]
