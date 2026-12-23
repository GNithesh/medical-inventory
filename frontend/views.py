from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie


@ensure_csrf_cookie
def app(request):
    """Serve the page. Everything on it is loaded from the API."""
    return render(request, "frontend/index.html")
