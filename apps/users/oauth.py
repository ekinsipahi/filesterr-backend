"""
OAuth Provider'lar.

Her provider:
  get_auth_url()        → kullanıcıyı yönlendir
  exchange_code(code)   → access_token al
  get_user_info(token)  → email, provider_id, name, avatar_url döndür

Yeni provider eklemek = OAuthProvider'dan inherit et + PROVIDER_MAP'e ekle.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from django.conf import settings


@dataclass
class OAuthUserInfo:
    provider:    str
    provider_id: str
    email:       str
    name:        str | None
    avatar_url:  str | None


class OAuthProvider(ABC):

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def get_auth_url(self, state: str) -> str: ...

    @abstractmethod
    def exchange_code(self, code: str) -> str: ...   # → access_token

    @abstractmethod
    def get_user_info(self, access_token: str) -> OAuthUserInfo: ...


# ── Google ─────────────────────────────────────────────────────────────────────

class GoogleOAuthProvider(OAuthProvider):
    name = 'google'

    _AUTH_URL  = 'https://accounts.google.com/o/oauth2/v2/auth'
    _TOKEN_URL = 'https://oauth2.googleapis.com/token'
    _INFO_URL  = 'https://www.googleapis.com/oauth2/v3/userinfo'

    def get_auth_url(self, state: str) -> str:
        params = {
            'client_id':     settings.GOOGLE_CLIENT_ID,
            'redirect_uri':  settings.GOOGLE_REDIRECT_URI,
            'response_type': 'code',
            'scope':         'openid email profile',
            'access_type':   'offline',
            'state':         state,
            'prompt':        'select_account',
        }
        return f'{self._AUTH_URL}?{urlencode(params)}'

    def exchange_code(self, code: str) -> str:
        resp = httpx.post(self._TOKEN_URL, data={
            'code':          code,
            'client_id':     settings.GOOGLE_CLIENT_ID,
            'client_secret': settings.GOOGLE_CLIENT_SECRET,
            'redirect_uri':  settings.GOOGLE_REDIRECT_URI,
            'grant_type':    'authorization_code',
        }, timeout=10)
        resp.raise_for_status()
        return resp.json()['access_token']

    def get_user_info(self, access_token: str) -> OAuthUserInfo:
        resp = httpx.get(
            self._INFO_URL,
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        return OAuthUserInfo(
            provider=self.name,
            provider_id=data['sub'],
            email=data['email'],
            name=data.get('name'),
            avatar_url=data.get('picture'),
        )


# ── GitHub ─────────────────────────────────────────────────────────────────────

class GitHubOAuthProvider(OAuthProvider):
    name = 'github'

    _AUTH_URL  = 'https://github.com/login/oauth/authorize'
    _TOKEN_URL = 'https://github.com/login/oauth/access_token'
    _INFO_URL  = 'https://api.github.com/user'
    _EMAIL_URL = 'https://api.github.com/user/emails'

    def get_auth_url(self, state: str) -> str:
        params = {
            'client_id':    settings.GITHUB_CLIENT_ID,
            'redirect_uri': settings.GITHUB_REDIRECT_URI,
            'scope':        'read:user user:email',
            'state':        state,
        }
        return f'{self._AUTH_URL}?{urlencode(params)}'

    def exchange_code(self, code: str) -> str:
        resp = httpx.post(
            self._TOKEN_URL,
            data={
                'code':          code,
                'client_id':     settings.GITHUB_CLIENT_ID,
                'client_secret': settings.GITHUB_CLIENT_SECRET,
                'redirect_uri':  settings.GITHUB_REDIRECT_URI,
            },
            headers={'Accept': 'application/json'},
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()['access_token']

    def get_user_info(self, access_token: str) -> OAuthUserInfo:
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Accept': 'application/vnd.github+json',
        }

        user_resp = httpx.get(self._INFO_URL, headers=headers, timeout=10)
        user_resp.raise_for_status()
        user_data = user_resp.json()

        # GitHub email gizli olabilir → ayrıca çek
        email = user_data.get('email')
        if not email:
            email_resp = httpx.get(self._EMAIL_URL, headers=headers, timeout=10)
            email_resp.raise_for_status()
            emails = email_resp.json()
            primary = next(
                (e for e in emails if e.get('primary') and e.get('verified')),
                None,
            )
            email = primary['email'] if primary else None

        return OAuthUserInfo(
            provider=self.name,
            provider_id=str(user_data['id']),
            email=email,
            name=user_data.get('name') or user_data.get('login'),
            avatar_url=user_data.get('avatar_url'),
        )


# ── Registry ───────────────────────────────────────────────────────────────────

PROVIDER_MAP: dict[str, OAuthProvider] = {
    'google': GoogleOAuthProvider(),
    'github': GitHubOAuthProvider(),
}


def get_provider(name: str) -> OAuthProvider:
    provider = PROVIDER_MAP.get(name)
    if not provider:
        raise ValueError(f'Unknown OAuth provider: {name}')
    return provider
