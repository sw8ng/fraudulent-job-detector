import sys
import socket
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from url_utils import domain_for, validate_public_url
from get_domain_info import get_domain_info
import get_domain_info as domain_tool


class URLUtilityTests(unittest.TestCase):
    def test_standalone_domain_lookup_normalizes_subdomain(self):
        requested = []
        def handler(request):
            requested.append(str(request.url))
            return httpx.Response(200, json={"events": []})
        client = httpx.Client(transport=httpx.MockTransport(handler))
        with patch.object(domain_tool.httpx, "Client", return_value=client), patch.object(domain_tool, "validate_public_url"):
            result = get_domain_info("https://jobs.example.com/apply")
        self.assertEqual(result["domain"], "example.com")
        self.assertTrue(result["lookup_success"])
        self.assertEqual(requested, ["https://rdap.org/domain/example.com"])

    def test_domain_and_deceptive_subdomain(self):
        self.assertEqual(domain_for('https://careers.example.com/jobs'), 'example.com')
        self.assertEqual(domain_for('https://example.com.attacker.com'), 'attacker.com')

    def test_private_destinations_are_rejected(self):
        addresses=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
        with patch('url_utils.socket.getaddrinfo', return_value=addresses):
            with self.assertRaisesRegex(ValueError, 'public IP'):
                validate_public_url('https://example.com')

    def test_credentials_and_non_http_urls_are_rejected(self):
        for url in ('file:///tmp/file', 'https://user:password@example.com'):
            with self.assertRaises(ValueError):
                validate_public_url(url)
