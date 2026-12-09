from django.http import JsonResponse
from django.templatetags.static import static


def manifest(request):
    return JsonResponse({'name': 'Futuro Construcciones', 'short_name': 'Futuro',
        'start_url': '/', 'scope': '/', 'display': 'standalone',
        'background_color': '#0f172a', 'theme_color': '#0f172a',
        'icons': [{'src': static('flota/app-icon-tight.png') + '?v=3', 'sizes': '1254x1254',
                   'type': 'image/png', 'purpose': 'any'}]})
