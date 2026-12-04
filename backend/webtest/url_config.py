"""Centralized WebTest target server URL resolution and classification.

Target server base URLs can be overridden in the repo-root ``.env`` file via
``WEBTEST_<ENV>_<APP>_URL`` variables (e.g. ``WEBTEST_DEV_FDA_URL``). When a
variable is unset or blank, the URL stored in ``webtest_tasks`` is used as-is.
"""

import os
from urllib.parse import urlparse


WEBTEST_ENV_VARS = {
    ('PROD', 'FDA'): 'WEBTEST_PROD_FDA_URL',
    ('PROD', 'CDER-CBER'): 'WEBTEST_PROD_CDER_URL',
    ('PUBLIC', 'FDA'): 'WEBTEST_PUBLIC_FDA_URL',
    ('PUBLIC', 'CDER-CBER'): 'WEBTEST_PUBLIC_CDER_URL',
    ('TEST', 'FDA'): 'WEBTEST_TEST_FDA_URL',
    ('TEST', 'CDER-CBER'): 'WEBTEST_TEST_CDER_URL',
    ('DEV', 'FDA'): 'WEBTEST_DEV_FDA_URL',
    ('DEV', 'CDER-CBER'): 'WEBTEST_DEV_CDER_URL',
}

_LEGACY_HOST_RULES = (
    ('nctr-crs.fda.gov', 'PUBLIC'),
    ('ncsvmlblapptst2', 'TEST'),
    ('ncsvmdbbapp-dev', 'DEV'),
    ('fdalabel.fda.gov', 'PROD'),
)


def _get_configured_bases():
    """Return ``((server, app_ver), base_url)`` pairs for non-empty env vars."""
    configured = []
    for key, env_name in WEBTEST_ENV_VARS.items():
        val = (os.getenv(env_name) or '').strip().rstrip('/')
        if val:
            configured.append((key, val))
    # Match longest prefix first so more specific paths/hosts win.
    configured.sort(key=lambda item: len(item[1]), reverse=True)
    return configured


def parse_server_and_version(url: str, stored_version: str = '') -> tuple[str, str]:
    """Infer ``(server, app_ver)`` from a WebTest URL (and optional stored version)."""
    raw_url = (url or '').strip()
    url_lower = raw_url.lower()

    # 1. Match against configured .env base URLs first so renamed hosts are recognized.
    for (server, app_ver), base_url in _get_configured_bases():
        base_lower = base_url.lower()
        if url_lower == base_lower or url_lower.startswith(base_lower + '/'):
            return server, app_ver

    # 2. Fall back to legacy hostname substrings.
    server = 'Unknown'
    for substr, srv in _LEGACY_HOST_RULES:
        if substr in url_lower:
            server = srv
            break

    if server == 'Unknown':
        host_lower = (urlparse(raw_url).hostname or '').lower()
        if 'dev' in host_lower:
            server = 'DEV'
        elif 'tst' in host_lower or 'test' in host_lower:
            server = 'TEST'

    if server == 'Unknown' and stored_version:
        sv_upper = stored_version.upper()
        for candidate in ('PROD', 'PUBLIC', 'TEST', 'DEV'):
            if candidate in sv_upper:
                server = candidate
                break

    if '/fdalabel-r/' in url_lower or url_lower.endswith('/fdalabel-r'):
        app_ver = 'CDER-CBER'
    elif '/fdalabel/' in url_lower or url_lower.endswith('/fdalabel'):
        app_ver = 'FDA'
    elif stored_version and 'CDER' in stored_version.upper():
        app_ver = 'CDER-CBER'
    else:
        app_ver = 'FDA'

    return server, app_ver


def get_combined_version(url: str, stored_version: str = '') -> str:
    """Return canonical ``'<SERVER> - <APP>'`` label for a WebTest URL."""
    server, app_ver = parse_server_and_version(url, stored_version=stored_version)
    return f'{server} - {app_ver}'


def resolve_webtest_url(url: str, stored_version: str = '') -> str:
    """Apply the matching ``WEBTEST_*_URL`` prefix from ``.env`` if configured."""
    raw_url = (url or '').strip()
    if not raw_url:
        return raw_url

    server, app_ver = parse_server_and_version(raw_url, stored_version=stored_version)
    env_name = WEBTEST_ENV_VARS.get((server, app_ver))
    if not env_name:
        return raw_url

    override = (os.getenv(env_name) or '').strip().rstrip('/')
    if not override:
        return raw_url

    url_lower = raw_url.lower()
    override_lower = override.lower()
    override_has_app = (
        override_lower.endswith('/fdalabel-r')
        or override_lower.endswith('/fdalabel')
        or '/fdalabel-r/' in override_lower
        or '/fdalabel/' in override_lower
    )

    for marker in ('/fdalabel-r/', '/fdalabel/'):
        idx = url_lower.find(marker)
        if idx != -1:
            suffix = raw_url[idx + len(marker):]
            if override_has_app:
                return f'{override}/{suffix}' if suffix else override
            return f'{override}{marker}{suffix}'

    parsed_raw = urlparse(raw_url)
    parsed_ovr = urlparse(override)
    if parsed_ovr.scheme and parsed_ovr.netloc:
        path = parsed_raw.path or ''
        query = f'?{parsed_raw.query}' if parsed_raw.query else ''
        frag = f'#{parsed_raw.fragment}' if parsed_raw.fragment else ''
        return f'{parsed_ovr.scheme}://{parsed_ovr.netloc}{path}{query}{frag}'

    return raw_url
