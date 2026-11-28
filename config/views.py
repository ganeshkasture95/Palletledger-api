from django.http import JsonResponse


def server_error(request):
    """JSON 500 in the API's standard error shape, so the UI never receives an HTML error page."""
    return JsonResponse(
        {"code": "SERVER_ERROR", "detail": "Something went wrong on the server. Please try again.", "fields": {}},
        status=500,
    )
