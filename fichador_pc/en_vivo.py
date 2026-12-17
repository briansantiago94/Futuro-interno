"""Avisos en vivo del MB360: el reloj informa cada fichada en el momento en que ocurre.

Reemplaza a ZK.live_capture de pyzk 0.9, que entra en un bucle infinito si el reloj manda
un evento de un tamaño que no conoce. Acá lo desconocido se descarta: lo recupera la
lectura completa siguiente, que sigue corriendo cada 30 segundos.
"""
import socket
from struct import unpack

EF_ATTLOG = 1
CMD_REG_EVENT = 500
# Tamaños de evento conocidos: (tamaño, formato del ID).
SIZES = ((12, 'int'), (32, 'str'), (36, 'str'), (52, 'str'))


def parse_events(data, decode_time):
    """Devuelve (id, fecha) por cada fichada del paquete; corta ante un tamaño desconocido."""
    events = []
    while len(data) >= 12:
        if len(data) == 12:
            user_id, timehex, size = unpack('<I', data[:4])[0], data[6:12], 12
        elif len(data) in (32, 36) or len(data) >= 52:
            size = 52 if len(data) >= 52 else len(data)
            user_id, timehex = data[:24], data[26:32]
        else:
            break  # tamaño desconocido: lo recupera la lectura completa
        data = data[size:]
        if isinstance(user_id, bytes):
            user_id = user_id.split(b'\x00')[0].decode(errors='ignore')
        events.append((str(user_id), decode_time(timehex)))
    return events


def listen(device, seconds, on_event, monotonic):
    """Escucha avisos durante `seconds` por la conexión ya abierta. Devuelve cuántas fichadas llegaron."""
    sock = device._ZK__sock
    count = 0
    device.cancel_capture()
    device.verify_user()
    if not device.is_enabled:
        device.enable_device()
    device.reg_event(EF_ATTLOG)
    sock.settimeout(1)
    end = monotonic() + seconds
    try:
        while monotonic() < end:
            try:
                packet = sock.recv(1032)
            except socket.timeout:
                continue
            if not packet:
                raise ConnectionError('El reloj cerró la conexión')
            device._ZK__ack_ok()
            offset = 8 if device.tcp else 0
            if len(packet) < offset + 8:
                continue
            command = unpack('<H', packet[offset:offset + 2])[0]
            if command != CMD_REG_EVENT:
                continue
            for user_id, stamp in parse_events(packet[offset + 8:], device._ZK__decode_timehex):
                on_event(user_id, stamp)
                count += 1
    finally:
        try:
            sock.settimeout(device._ZK__timeout)
            device.reg_event(0)
        except Exception:
            pass  # la conexión se cierra igual al terminar el ciclo
    return count
