import os
import unittest
from unittest.mock import patch

from llm.errors import LLMPolicyError
from triage.embeddings import get_embedding


class EmbeddingPolicyTests(unittest.TestCase):
    def test_local_only_blocks_external_embeddings_before_network_call(self):
        with patch.dict(os.environ, {"LLM_LOCAL_ONLY": "true"}):
            with patch("triage.embeddings.httpx.post") as post:
                with self.assertRaises(LLMPolicyError):
                    get_embedding("patient symptom text")
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
