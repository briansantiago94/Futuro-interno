"""Corrige la hora del MB360 con la hora de Windows verificada por NTP (ex FuturoHoraFichador).

Mismo criterio que el programa anterior: solo ajusta si el reloj difiere más de 30 s, solo si la
hora de la PC está verificada por NTP (error máximo 120 s) y la zona horaria es UTC-3, y confirma
el ajuste leyendo de nuevo. No lee ni borra usuarios o fichadas.
"""
import socket
import struct
import time
from datetime import datetime, timedelta

UMBRAL_SEGUNDOS = 30
MAX_ERROR_PC = 120
TOLERANCIA_CONFIRMACION = 5
SERVIDORES = ('time.windows.com', 'time.cloudflare.com', 'time.google.com')


def consultar_ntp(server, timeout=4):
    t0 = time.time()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.connect((server, 123))
        sock.send(b'\x1b' + bytes(47))
        packet = sock.recv(512)
    t1 = time.time()
    if len(packet) < 48 or (packet[0] & 7) != 4 or packet[1] not in range(1, 16) or packet[0] >> 6 == 3:
        raise ValueError('respuesta NTP inválida')
    seconds, fraction = struct.unpack('!II', packet[40:48])
    remote = seconds - 2208988800 + fraction / 2**32
    return remote - (t0 + t1) / 2, t1 - t0


def comprobar_ntp(query=consultar_ntp):
    errores = []
    for server in SERVIDORES:
        try:
            offset, demora = query(server)
            if demora > 4 or abs(offset) > MAX_ERROR_PC:
                raise ValueError('hora de la PC fuera del margen aceptado')
            return server, offset
        except (OSError, ValueError, struct.error) as exc:
            errores.append(f'{server}: {exc}')
    raise RuntimeError('No se pudo verificar la hora de la PC: ' + '; '.join(errores))


def zona_correcta(now=None):
    now = now or datetime.now().astimezone()
    return now.utcoffset() == timedelta(hours=-3)


def ajustar(device, now=datetime.now, ntp=comprobar_ntp, sleep=time.sleep, zona=zona_correcta):
    """Devuelve el texto del resultado; lanza RuntimeError si no pudo comprobar o ajustar."""
    if not zona():
        raise RuntimeError('La zona horaria de Windows no corresponde a UTC-3; ajuste suspendido.')
    server, offset = ntp()
    before = now()
    device_time = device.get_time()
    after = now()
    delta = (device_time - (before + (after - before) / 2)).total_seconds()
    if abs(delta) <= UMBRAL_SEGUNDOS:
        return f'Hora del reloj correcta (diferencia {delta:.1f} s; PC verificada con {server}, {offset:.1f} s).'
    device.set_time(now())
    sleep(3)
    remaining = (device.get_time() - now()).total_seconds()
    if abs(remaining) > TOLERANCIA_CONFIRMACION:
        raise RuntimeError(f'El reloj no confirmó el ajuste; diferencia restante {remaining:.1f} s.')
    return f'Hora del reloj corregida: diferencia {delta:.1f} s, ahora {remaining:.1f} s (fuente {server}).'
