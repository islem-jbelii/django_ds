"""
Semantic cache using Redis and vector similarity.

Caches LLM responses indexed by query embedding similarity.
On cache hit (similarity ≥ threshold), returns cached response without calling LLM.
"""

import json
import logging
from typing import Optional

import redis
from django.conf import settings
from openai import OpenAI

from apps.gateway.exceptions import CacheError
from apps.gateway.providers.base import LLMResponse

logger = logging.getLogger(__name__)


class SemanticCache:
    """
    Redis-backed semantic response cache using vector similarity.

    Caches embeddings and LLM responses indexed by embedding vectors.
    Detects semantically similar queries (similarity ≥ threshold) and returns cached responses.

    Configuration (from settings):
        SEMANTIC_CACHE_ENABLED: Whether caching is on (default: True)
        SEMANTIC_CACHE_TTL: Time-to-live in seconds (default: 3600)
        SEMANTIC_CACHE_SIMILARITY_THRESHOLD: Min similarity for cache hit (default: 0.95)

    Storage in Redis:
        sc:keys → SET of all cache entry keys
        sc:{hash}:embed → Embedding vector (JSON list)
        sc:{hash}:resp → LLMResponse (JSON)

    Example:
        cache = SemanticCache(redis_client)
        cached = cache.get("What is the weather?")
        if cached:
            return cached
        response = llm.complete(...)
        cache.set("What is the weather?", response)
    """

    def __init__(self, redis_client: redis.Redis, openai_client: Optional[OpenAI] = None):
        """
        Initialize the semantic cache.

        Args:
            redis_client: Redis client for storage.
            openai_client: OpenAI client for embeddings. If None, creates a new one.
        """
        self.redis = redis_client
        self.openai = openai_client or OpenAI()
        self.cache_prefix = "sc"
        self.enabled = getattr(settings, "SEMANTIC_CACHE_ENABLED", True)
        self.ttl = getattr(settings, "SEMANTIC_CACHE_TTL", 3600)
        self.similarity_threshold = getattr(
            settings, "SEMANTIC_CACHE_SIMILARITY_THRESHOLD", 0.95
        )
        self.embedding_model = "text-embedding-3-small"

    def get(self, query: str) -> Optional[LLMResponse]:
        """
        Retrieve a cached response if a semantically similar query exists.

        Args:
            query: User query string.

        Returns:
            Cached LLMResponse if hit (similarity ≥ threshold), else None.
        """
        if not self.enabled:
            logger.debug("Semantic cache disabled")
            return None

        try:
            # Get the embedding for the incoming query
            query_embedding = self._get_embedding(query)
            if not query_embedding:
                return None

            # Get all stored embeddings and find the best match
            best_match = self._find_best_match(query_embedding)
            if best_match is None:
                logger.debug("No cache hit for query (similarity low)")
                return None

            cache_key, similarity = best_match
            logger.info("Semantic cache hit (similarity: %.2f)", similarity)

            # Retrieve the cached response
            resp_json = self.redis.get(f"{cache_key}:resp")
            if not resp_json:
                logger.warning("Cache key exists but response missing: %s", cache_key)
                return None

            return self._deserialize_response(resp_json)

        except CacheError as e:
            logger.warning("Cache retrieval error: %s", str(e))
            return None

        except Exception as e:
            logger.error("Unexpected cache error: %s", str(e))
            return None

    def set(self, query: str, response: LLMResponse) -> None:
        """
        Store a response in the cache with its query embedding.

        Args:
            query: User query string.
            response: LLMResponse to cache.
        """
        if not self.enabled:
            logger.debug("Semantic cache disabled, not storing")
            return

        try:
            # Get the embedding for the query
            embedding = self._get_embedding(query)
            if not embedding:
                return

            # Generate a cache key (hash of query)
            cache_key = f"{self.cache_prefix}:{hash(query) % (2**31)}"

            # Serialize and store
            embed_json = json.dumps(embedding)
            resp_json = self._serialize_response(response)

            # Use a pipeline to store both in one transaction
            pipe = self.redis.pipeline()
            pipe.sadd(f"{self.cache_prefix}:keys", cache_key)
            pipe.setex(f"{cache_key}:embed", self.ttl, embed_json)
            pipe.setex(f"{cache_key}:resp", self.ttl, resp_json)
            pipe.execute()

            logger.info("Cached response for query (TTL: %d seconds)", self.ttl)

        except CacheError as e:
            logger.warning("Cache storage error: %s", str(e))

        except Exception as e:
            logger.error("Unexpected error storing cache: %s", str(e))

    def _get_embedding(self, text: str) -> Optional[list[float]]:
        """
        Get embedding vector for text using OpenAI API.

        Args:
            text: Text to embed.

        Returns:
            Embedding vector (list of floats) or None if embedding fails.

        Raises:
            CacheError: If the embedding API call fails (optional recovery).
        """
        try:
            response = self.openai.embeddings.create(
                model=self.embedding_model,
                input=text,
            )
            return response.data[0].embedding

        except Exception as e:
            logger.error("Failed to generate embedding: %s", str(e))
            return None

    def _find_best_match(self, query_embedding: list[float]) -> Optional[tuple[str, float]]:
        """
        Find the highest-similarity cached embedding.

        Args:
            query_embedding: Embedding vector for the incoming query.

        Returns:
            Tuple of (cache_key, similarity) if similarity ≥ threshold, else None.
        """
        try:
            # Get all cache keys
            cache_keys = self.redis.smembers(f"{self.cache_prefix}:keys")
            if not cache_keys:
                return None

            best_similarity = 0.0
            best_key = None

            for cache_key in cache_keys:
                cache_key_str = cache_key.decode() if isinstance(cache_key, bytes) else cache_key
                embed_json = self.redis.get(f"{cache_key_str}:embed")
                if not embed_json:
                    continue

                try:
                    cached_embedding = json.loads(embed_json)
                    similarity = self._cosine_similarity(query_embedding, cached_embedding)

                    if similarity > best_similarity:
                        best_similarity = similarity
                        best_key = cache_key_str

                except json.JSONDecodeError:
                    logger.warning("Invalid embedding JSON for key %s", cache_key_str)
                    continue

            if best_key and best_similarity >= self.similarity_threshold:
                return (best_key, best_similarity)

            return None

        except Exception as e:
            logger.error("Error finding best match: %s", str(e))
            return None

    def _cosine_similarity(self, vec_a: list[float], vec_b: list[float]) -> float:
        """
        Compute cosine similarity between two vectors.

        Args:
            vec_a: First vector.
            vec_b: Second vector.

        Returns:
            Cosine similarity (0.0 to 1.0).
        """
        try:
            if len(vec_a) != len(vec_b) or len(vec_a) == 0:
                return 0.0

            dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
            magnitude_a = sum(a * a for a in vec_a) ** 0.5
            magnitude_b = sum(b * b for b in vec_b) ** 0.5

            if magnitude_a == 0 or magnitude_b == 0:
                return 0.0

            return dot_product / (magnitude_a * magnitude_b)

        except (TypeError, ValueError) as e:
            logger.error("Error computing similarity: %s", str(e))
            return 0.0

    def _serialize_response(self, response: LLMResponse) -> str:
        """Serialize an LLMResponse to JSON for storage."""
        data = {
            "content": response.content,
            "model": response.model,
            "provider": response.provider,
            "finish_reason": response.finish_reason,
            "usage": {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
            },
            "tool_calls": [
                {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                for tc in response.tool_calls
            ],
        }
        return json.dumps(data)

    def _deserialize_response(self, resp_json: bytes | str) -> LLMResponse:
        """Deserialize a JSON response back to an LLMResponse object."""
        from apps.gateway.providers.base import TokenUsage, ToolCall

        resp_str = resp_json.decode() if isinstance(resp_json, bytes) else resp_json
        data = json.loads(resp_str)

        tool_calls = [
            ToolCall(id=tc["id"], name=tc["name"], arguments=tc["arguments"])
            for tc in data.get("tool_calls", [])
        ]

        return LLMResponse(
            content=data["content"],
            model=data["model"],
            provider=data["provider"],
            finish_reason=data.get("finish_reason", "stop"),
            usage=TokenUsage(
                input_tokens=data["usage"]["input_tokens"],
                output_tokens=data["usage"]["output_tokens"],
            ),
            tool_calls=tool_calls,
        )
