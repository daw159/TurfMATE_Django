from django.urls import include, path

urlpatterns = [
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("customer/", include("customer.urls")),
    path("owner/", include("owner.urls")),
    path("staff/", include("staff.urls")),
    path("super-admin/", include("super_admin.urls")),
]
