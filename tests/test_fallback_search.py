"""Tests for src/utils/fallback_search.py.

Standard library only. Run from the repository root:

    python -m unittest discover -s tests -t . -v

Rows are cached the way src/knowledge_graph.py caches them: the result of
`select=id,content,metadata` on the `thoughts` table.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.utils import fallback_search


def _row(row_id: int, content: str) -> dict:
    return {"id": row_id, "content": content, "metadata": {}}


class KeywordSearchFallbackTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cache_file = Path(tmp.name) / "thought_cache.jsonl"
        patcher = mock.patch.object(fallback_search, "_CACHE_FILE", cache_file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_cache_returns_empty_list(self) -> None:
        self.assertEqual(fallback_search.keyword_search_fallback("circuit"), [])

    def test_blank_query_returns_ten_most_recent(self) -> None:
        fallback_search.cache_thoughts([_row(i, f"note {i}") for i in range(12)])
        result = fallback_search.keyword_search_fallback("")
        self.assertEqual([r["id"] for r in result], list(range(2, 12)))

    def test_matching_query_returns_matching_row(self) -> None:
        fallback_search.cache_thoughts([
            _row(1, "Circuit breaker opened on the Supabase call"),
            _row(2, "Heartbeat ok"),
        ])
        result = fallback_search.keyword_search_fallback("circuit")
        self.assertEqual([r["id"] for r in result], [1])

    def test_query_with_no_match_returns_empty_list(self) -> None:
        fallback_search.cache_thoughts([_row(1, "Heartbeat ok")])
        self.assertEqual(fallback_search.keyword_search_fallback("circuit"), [])

    def test_rare_term_outranks_common_term(self) -> None:
        # "supabase" is in three rows, "circuit" in one. Row 1 matches only
        # the common term and is cached first; row 4 matches only the rare
        # term. Weighting by how few rows contain a term ranks row 4 first.
        fallback_search.cache_thoughts([
            _row(1, "supabase write retried"),
            _row(2, "supabase heartbeat ok"),
            _row(3, "supabase deploy finished"),
            _row(4, "circuit opened"),
        ])
        result = fallback_search.keyword_search_fallback("circuit supabase")
        self.assertEqual(result[0]["id"], 4)
        self.assertEqual(len(result), 4)

    def test_returns_at_most_ten_results(self) -> None:
        fallback_search.cache_thoughts([_row(i, "circuit opened") for i in range(15)])
        self.assertEqual(len(fallback_search.keyword_search_fallback("circuit")), 10)


if __name__ == "__main__":
    unittest.main()
