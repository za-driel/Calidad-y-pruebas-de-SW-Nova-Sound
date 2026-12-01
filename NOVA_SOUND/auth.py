"""Sesión y control de acceso por rol."""
from functools import wraps

from flask import abort, g, jsonify, redirect, request, session, url_for

import config


def usuario_actual():
    """Usuario en sesión con el rol releído de la BD (un cambio de rol aplica de inmediato)."""
    u = session.get("usuario")
    if not u:
        return None
    if "usuario_fresco" not in g:
        from services import usuarios   # import tardío: evita ciclos
        try:
            vivo = usuarios.por_id(u["id"])
        except Exception:               # BD no disponible: se conserva lo de la sesión
            vivo = u
        if vivo is None:                # usuario eliminado
            session.clear()
            g.usuario_fresco = None
        else:
            g.usuario_fresco = {**u, "rol": vivo["rol"], "nombre": vivo["nombre"]}
    return g.usuario_fresco


def _sin_sesion():
    if request.path.startswith("/api/"):
        return jsonify(error="Sesión expirada. Inicia sesión de nuevo."), 401
    return redirect(url_for("index"))


def modulo_requerido(modulo):
    """Decorador: exige sesión y que el rol tenga permiso sobre `modulo`."""
    permitidos = config.PERMISOS[modulo]

    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            u = usuario_actual()
            if not u:
                return _sin_sesion()
            if permitidos is not None and u["rol"] not in permitidos:
                if request.path.startswith("/api/"):
                    return jsonify(error="No tienes permiso para esta acción."), 403
                abort(403)
            return f(*args, **kwargs)

        return wrapper

    return deco
