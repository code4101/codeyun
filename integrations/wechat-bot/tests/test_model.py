import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

from wechat_bot.model import ModelConfig, ModelError, complete


class ModelTest(unittest.TestCase):
    def test_configuration_and_provider_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "config.toml"
            file.write_text('[model]\nbase_url="https://provider.example/v1/"\nname="demo"\nkey_env="BOT_TEST_KEY"')
            config = ModelConfig.load(file)

        def handle(request):
            self.assertEqual(str(request.url), "https://provider.example/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer test-token")
            self.assertEqual(request.method, "POST")
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        with patch.dict(os.environ, {"BOT_TEST_KEY": "test-token"}), httpx.Client(
                transport=httpx.MockTransport(handle)) as client:
            self.assertEqual(complete(config, client, [{"role": "user", "content": "hello"}]), "OK")

    def test_no_redirect_or_secret_in_error(self):
        calls = []

        def handle(request):
            calls.append(request.url.host)
            return httpx.Response(307, headers={"Location": "https://other.example"},
                                  text="private details")

        with httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True) as client:
            with self.assertRaisesRegex(ModelError, "HTTP 307"):
                complete(ModelConfig("https://provider.example/v1", "demo"), client, [])
        self.assertEqual(calls, ["provider.example"])
