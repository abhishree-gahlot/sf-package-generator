from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

from backend.constants import (
    DEFAULT_AI_MODEL,
    DEFAULT_AI_TIMEOUT_SECONDS,
    ENV_AI_DISABLED,
    ENV_AI_MODEL,
    ENV_AI_TIMEOUT,
    ENV_GEMINI_API_KEY,
)
from backend.interfaces import IAIService
from backend.models import DeploymentBundle

logger = logging.getLogger(__name__)


class LocalFallbackAdapter(IAIService):

    @property
    def provider_name(self) -> str:
        return "LocalFallbackAdapter (offline)"

    def summarize_release(self, bundle: DeploymentBundle) -> str:
        active = bundle.manifest.active_items
        destructive = bundle.manifest.destructive_items
        unsupported = bundle.manifest.unsupported_items

        type_counts: dict[str, int] = {}
        for item in active:
            type_counts[item.metadata_type] = type_counts.get(item.metadata_type, 0) + 1

        summary_parts: list[str] = [
            f"Release '{bundle.release_title}' compares '{bundle.base_ref}' to '{bundle.target_ref}' "
            f"(API {bundle.api_version}) with risk level {bundle.risk.level}."
        ]

        if active:
            breakdown = ", ".join(
                f"{count} {metadata_type}"
                for metadata_type, count in sorted(type_counts.items())
            )
            summary_parts.append(f"Includes {len(active)} active component(s): {breakdown}.")
        if destructive:
            summary_parts.append(
                f"Includes {len(destructive)} destructive removal(s) in destructiveChanges.xml."
            )
        if unsupported:
            summary_parts.append(
                f"Flagged {len(unsupported)} unsupported file(s) for manual review."
            )
        if bundle.tickets:
            summary_parts.append(f"Referenced tickets: {', '.join(bundle.tickets)}.")
        if bundle.test_suggestion.test_level:
            summary_parts.append(
                f"Recommended Apex test flag: {bundle.test_suggestion.test_level}."
            )
        else:
            summary_parts.append("No Apex classes or triggers changed; test flag omitted.")

        return " ".join(summary_parts)


class GeminiRestAdapter(IAIService):

    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_AI_MODEL,
        timeout_seconds: int = DEFAULT_AI_TIMEOUT_SECONDS,
        fallback: IAIService | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._model = model.strip() or DEFAULT_AI_MODEL
        self._timeout = max(1, timeout_seconds)
        self._fallback = fallback or LocalFallbackAdapter()
        self.used_fallback = False
        self.last_error: str | None = None

    @property
    def provider_name(self) -> str:
        if self.used_fallback:
            return f"{self._fallback.provider_name} (Gemini unavailable)"
        return f"GeminiRestAdapter ({self._model})"

    def summarize_release(self, bundle: DeploymentBundle) -> str:
        self.used_fallback = False
        self.last_error = None
        if not self._api_key:
            self.used_fallback = True
            self.last_error = "GEMINI_API_KEY is not configured."
            return self._fallback.summarize_release(bundle)

        prompt = self._build_prompt(bundle)
        url = f"{self._BASE_URL}/{self._model}:generateContent"
        payload = json.dumps(
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 250},
            }
        ).encode("utf-8")

        request = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw_body = response.read().decode("utf-8", errors="replace")
            data = json.loads(raw_body)
            text = self._extract_text(data)
            if text:
                return text
            self.last_error = "Gemini response did not contain summary text."
            logger.debug("AI summary fallback triggered: %s", self.last_error)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            self.last_error = self._sanitize_error(f"Gemini request failed ({type(exc).__name__}): {exc}")
            logger.debug("AI summary fallback triggered: %s", self.last_error)

        self.used_fallback = True
        return self._fallback.summarize_release(bundle)

    def _sanitize_error(self, message: str) -> str:
        if self._api_key:
            return message.replace(self._api_key, "[REDACTED]")
        return message

    @staticmethod
    def _build_prompt(bundle: DeploymentBundle) -> str:
        active_lines = [
            f"- [{item.change_type}] {item.metadata_type}: {item.member_name}"
            for item in bundle.manifest.active_items[:50]
        ]
        destructive_lines = [
            f"- [D] {item.metadata_type}: {item.member_name}"
            for item in bundle.manifest.destructive_items[:30]
        ]
        commit_lines = [
            f"- {commit.short_hash}: {commit.subject}" for commit in bundle.commits[:20]
        ]
        return (
            "Write a concise 2-4 sentence plain-English Salesforce release summary for "
            "a deployment checklist. Do NOT generate XML or markdown code blocks.\n\n"
            f"Release: {bundle.release_title}\n"
            f"Refs: {bundle.base_ref} -> {bundle.target_ref} (API {bundle.api_version})\n"
            f"Risk: {bundle.risk.level}\n"
            f"Tickets: {', '.join(bundle.tickets) or 'None'}\n"
            f"Active components ({len(bundle.manifest.active_items)}):\n"
            + ("\n".join(active_lines) or "None")
            + f"\nDestructive components ({len(bundle.manifest.destructive_items)}):\n"
            + ("\n".join(destructive_lines) or "None")
            + "\nCommits:\n"
            + ("\n".join(commit_lines) or "None")
        )

    @staticmethod
    def _extract_text(response_data: dict[str, Any]) -> str | None:
        candidates = response_data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return None
        content = candidates[0].get("content", {})
        parts = content.get("parts", [])
        if not isinstance(parts, list) or not parts:
            return None
        text = parts[0].get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()
        return None


def is_ai_disabled() -> bool:
    return os.environ.get(ENV_AI_DISABLED, "").strip().lower() in ("1", "true", "yes")


def create_ai_service(*, disable_ai: bool = False) -> IAIService:
    if disable_ai or is_ai_disabled():
        return LocalFallbackAdapter()

    api_key = os.environ.get(ENV_GEMINI_API_KEY, "").strip()
    if not api_key:
        return LocalFallbackAdapter()

    model = os.environ.get(ENV_AI_MODEL, DEFAULT_AI_MODEL).strip() or DEFAULT_AI_MODEL
    raw_timeout = os.environ.get(ENV_AI_TIMEOUT, str(DEFAULT_AI_TIMEOUT_SECONDS)).strip()
    try:
        timeout = int(raw_timeout)
    except ValueError:
        timeout = DEFAULT_AI_TIMEOUT_SECONDS

    return GeminiRestAdapter(api_key=api_key, model=model, timeout_seconds=timeout)
