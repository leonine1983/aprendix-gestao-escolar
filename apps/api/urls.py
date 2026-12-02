from django.urls import include, path

urlpatterns = [
    path("oauth/", include("apps.api.oauth_urls")),
    path("v1/", include("apps.api.v1.urls")),
]
