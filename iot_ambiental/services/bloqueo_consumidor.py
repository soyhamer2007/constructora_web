"""Exclusión de consumidores con la misma identidad en una cuenta local."""
import hashlib
import os
import tempfile
from contextlib import contextmanager


class ConsumidorYaActivo(Exception):
    pass


@contextmanager
def bloquear_consumidor(client_id):
    nombre = hashlib.sha256(client_id.encode('utf-8')).hexdigest()
    ruta = os.path.join(tempfile.gettempdir(), f'iic-mqtt-{nombre}.lock')
    flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
    descriptor = os.open(ruta, flags, 0o600)
    archivo = os.fdopen(descriptor, 'r+b')
    bloqueado = False
    try:
        if os.name == 'nt':
            import msvcrt
            if os.fstat(archivo.fileno()).st_size == 0:
                archivo.write(b'0')
                archivo.flush()
            archivo.seek(0)
            try:
                msvcrt.locking(archivo.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ConsumidorYaActivo('Ya existe un consumidor local para esta identidad MQTT.') from exc
        else:
            import fcntl
            try:
                fcntl.flock(archivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ConsumidorYaActivo('Ya existe un consumidor local para esta identidad MQTT.') from exc
        bloqueado = True
        yield
    finally:
        if bloqueado:
            if os.name == 'nt':
                archivo.seek(0)
                msvcrt.locking(archivo.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(archivo.fileno(), fcntl.LOCK_UN)
        archivo.close()
