"""로그인 허용 계정 (웹 Google 로그인과 MCP 연결이 같은 기준을 쓴다).

GOOGLE_OAUTH_ENABLED=1 이면 GOOGLE_OAUTH_ALLOWED_EMAILS(쉼표 구분) 또는 GOOGLE_OAUTH_HOSTED_DOMAINS 에
들어 있는 계정만 허용한다. 꺼져 있으면 모두 허용한다(로컬 실행).
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_list(name: str) -> frozenset[str]:
    return frozenset(item.strip().casefold() for item in os.getenv(name, "").split(",") if item.strip())


@dataclass(frozen=True)
class AccountPolicy:
    enabled: bool
    emails: frozenset[str]
    domains: frozenset[str]

    @classmethod
    def from_env(cls) -> AccountPolicy:
        return cls(os.getenv("GOOGLE_OAUTH_ENABLED") == "1", _env_list("GOOGLE_OAUTH_ALLOWED_EMAILS"),
                   _env_list("GOOGLE_OAUTH_HOSTED_DOMAINS"))

    def admits(self, email: str | None, hosted_domain: str | None = None) -> bool:
        if not self.enabled:
            return True
        return bool(email and (email.casefold() in self.emails
                               or hosted_domain and hosted_domain.casefold() in self.domains))
