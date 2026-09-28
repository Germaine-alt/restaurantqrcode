from django.conf import settings

def maptiler_key(request):
    return {"maptiler_key": settings.MAPTILER_API_KEY}