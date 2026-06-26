from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status


def custom_exception_handler(exc, context):
    """
    Tüm hataları tutarlı bir yapıya sokar:
    {
        "error": {
            "code": "validation_error",
            "message": "...",
            "detail": {...}   # opsiyonel
        }
    }
    """
    response = exception_handler(exc, context)

    if response is None:
        return Response(
            {'error': {'code': 'server_error', 'message': 'Internal server error.'}},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    error_payload = {
        'error': {
            'code':    _resolve_code(response.status_code),
            'message': _flatten_errors(response.data),
        }
    }

    if isinstance(response.data, dict) and len(response.data) > 1:
        error_payload['error']['detail'] = response.data

    response.data = error_payload
    return response


def _resolve_code(status_code: int) -> str:
    mapping = {
        400: 'bad_request',
        401: 'unauthorized',
        403: 'forbidden',
        404: 'not_found',
        405: 'method_not_allowed',
        409: 'conflict',
        429: 'rate_limited',
        503: 'service_unavailable',
    }
    return mapping.get(status_code, 'error')


def _flatten_errors(data) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, list):
        return ' '.join(str(e) for e in data)
    if isinstance(data, dict):
        for key in ('detail', 'non_field_errors', 'message'):
            if key in data:
                return _flatten_errors(data[key])
        first = next(iter(data.values()), 'Unknown error.')
        return _flatten_errors(first)
    return str(data)
