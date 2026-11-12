from django.http import JsonResponse
from django.templatetags.static import static


def manifest(request):
    return JsonResponse({'name': 'Futuro Construcciones', 'short_name': 'Futuro',
        'start_url': '/', 'scope': '/', 'display': 'standalone',
        'background_color': '#0f172a', 'theme_color': '#0f172a',
        'icons': [{'src': static('flota/app-icon.png') + '?v=2', 'sizes': '1024x1024',
                   'type': 'image/png', 'purpose': 'any maskable'}]})
