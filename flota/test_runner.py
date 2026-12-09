"""Runner de pruebas: los usuarios sembrados por migración entran con la clave histórica.

En producción esa clave pública obliga a definir una nueva (must_change_password). Las
pruebas históricas usan esos usuarios para ejercitar otras pantallas, así que el runner
los marca como ya cambiados; las pruebas de la clave inicial reactivan el indicador.
"""
from django.test.runner import DiscoverRunner


class Runner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        config = super().setup_databases(**kwargs)
        from flota.models import AppUser
        for alias in kwargs.get('aliases') or ():
            AppUser.objects.using(alias).update(must_change_password=False)
        return config
