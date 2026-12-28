from __future__ import annotations

import json
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.ai_service import GeminiRestAdapter, LocalFallbackAdapter
from backend.models import (
    DeploymentBundle,
    DeploymentItem,
    DeploymentManifest,
    RepoConfig,
    RiskAssessment,
    TestSuggestion,
)


def _make_bundle() -> DeploymentBundle:
    manifest = DeploymentManifest("61.0")
    manifest.add_item(DeploymentItem("ApexClass", "DemoCls", "A", "classes/DemoCls.cls"))
    return DeploymentBundle(
        repo=RepoConfig(1, "demo", Path("/tmp/demo"), "main", "61.0"),
        release_title="Demo Release",
        base_ref="main",
        target_ref="feat/demo",
        base_commit="11111111",
        target_commit="22222222",
        api_version="61.0",
        manifest=manifest,
        commits=[],
        tickets=["DEMO-1"],
        ignored_paths=[],
        general_warnings=[],
        integrity_warnings=[],
        test_suggestion=TestSuggestion("RunSpecifiedTests", ("DemoClsTest",), True),
        risk=RiskAssessment("MEDIUM"),
        deploy_command="sf project deploy start -x package.xml --test-level RunSpecifiedTests --tests DemoClsTest",
        ai_summary="",
        ai_source="",
        tasks=[],
    )


class TestAiService(unittest.TestCase):
    def test_local_fallback_adapter(self) -> None:
        adapter = LocalFallbackAdapter()
        text = adapter.summarize_release(_make_bundle())
        self.assertIn("Demo Release", text)
        self.assertIn("DEMO-1", text)
        self.assertIn("RunSpecifiedTests", text)

    def test_gemini_adapter_falls_back_on_network_error(self) -> None:
        adapter = GeminiRestAdapter(api_key="fake-key")
        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError("offline with fake-key"),
        ):
            summary = adapter.summarize_release(_make_bundle())
        self.assertTrue(adapter.used_fallback)
        self.assertIsNotNone(adapter.last_error)
        self.assertNotIn("fake-key", adapter.last_error)
        self.assertIn("[REDACTED]", adapter.last_error)
        self.assertIn("Demo Release", summary)

    def test_gemini_adapter_parses_valid_response_and_uses_header_auth(self) -> None:
        mock_response = MagicMock()
        mock_response.__enter__.return_value = mock_response
        mock_response.read.return_value = json.dumps(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "Added DemoCls with matching unit test coverage."}]
                        }
                    }
                ]
            }
        ).encode("utf-8")

        adapter = GeminiRestAdapter(api_key="fake-key")
        with patch("urllib.request.urlopen", return_value=mock_response) as mock_urlopen:
            summary = adapter.summarize_release(_make_bundle())
        sent_request = mock_urlopen.call_args.args[0]
        self.assertNotIn("fake-key", sent_request.full_url)
        self.assertEqual(sent_request.get_header("X-goog-api-key"), "fake-key")
        self.assertFalse(adapter.used_fallback)
        self.assertIsNone(adapter.last_error)
        self.assertEqual(summary, "Added DemoCls with matching unit test coverage.")


if __name__ == "__main__":
    unittest.main()
