"""Refus de l'API : toujours un code, que l'app traduit en français ET en arabe (frontend/lib/api.ts, clés
`err_<code>` de lib/i18n.tsx ; audit § 7.1). Le texte français (« detail ») reste pour les journaux et les outils.

- `error_body` / `error_response` : erreur métier Django (ValidationError, simple ou par champ) → detail, code,
  et `params` (variables du texte traduit : plaque, plafond…).
- `exception_handler` : erreurs de DRF (champ manquant, limite de débit, accès refusé, introuvable…) : leur code
  est ajouté à la réponse ; limite de débit : `params.minutes`.
Test : tests/test_api_error_codes.py (aucun refus sans code, chaque code traduit).
"""
import math

from django.core.exceptions import ValidationError
from rest_framework.exceptions import APIException, Throttled
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


def _first(exc: ValidationError) -> ValidationError:
    if hasattr(exc, "error_dict"):
        return next(error for errors in exc.error_dict.values() for error in errors.error_list)
    return exc.error_list[0]


def error_body(exc: ValidationError) -> dict:
    first = _first(exc)
    body = {"detail": exc.messages[0], "code": first.code or "invalid"}
    params = {k: v for k, v in (first.params or {}).items() if isinstance(v, (str, int, float))}
    if params:
        body["params"] = params
    return body


def error_response(exc: ValidationError, status: int = 400) -> Response:
    return Response(error_body(exc), status=status)


def _first_code(codes) -> str | None:
    if isinstance(codes, str):
        return codes
    if isinstance(codes, dict):
        codes = list(codes.values())
    for item in codes or []:
        found = _first_code(item)
        if found:
            return found
    return None


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None or not isinstance(response.data, dict) or "code" in response.data:
        return response
    if isinstance(exc, APIException):
        code = _first_code(exc.get_codes())
        if code:
            response.data["code"] = code
        if isinstance(exc, Throttled) and exc.wait:
            response.data["params"] = {"minutes": max(1, math.ceil(exc.wait / 60))}
    return response
