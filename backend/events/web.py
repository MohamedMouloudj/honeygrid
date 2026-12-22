from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def dashboard(request):
    """The HTML page. It holds no data itself: its JavaScript calls /api/stats/ with the
    user's session, so the page and the API share one set of permission rules."""
    return render(request, "events/dashboard.html")
