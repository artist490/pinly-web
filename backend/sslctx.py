# Общий SSL-контекст для исходящих запросов httpx.
#
# httpx по умолчанию строит SSL-контекст с CA-набором certifi на каждый
# AsyncClient — на медленной машине это до секунды на вызов. Контекст
# неизменяем по содержимому, поэтому строим один раз и передаём в
# verify=... везде, где создаётся клиент.

import ssl
from functools import lru_cache


@lru_cache(maxsize=1)
def shared_ssl_context() -> ssl.SSLContext:
    import certifi

    return ssl.create_default_context(cafile=certifi.where())
