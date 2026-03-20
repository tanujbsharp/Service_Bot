"""Embedding service using AWS Bedrock Titan or TF-IDF fallback."""

import json
import logging
import numpy as np
from typing import Optional

logger = logging.getLogger(__name__)


class BedrockEmbedder:
    """Generate text embeddings using AWS Bedrock Titan Embeddings v2."""

    def __init__(self, region: str, model_id: str = "amazon.titan-embed-text-v2:0"):
        import boto3
        self.client = boto3.client("bedrock-runtime", region_name=region)
        self.model_id = model_id
        self.dimension = 1024  # Titan v2 output dimension

    def embed(self, text: str) -> np.ndarray:
        """Embed a single text string.

        Args:
            text: The text to embed.

        Returns:
            Numpy array of shape (dimension,).
        """
        body = json.dumps({"inputText": text[:8000]})  # Titan has input limit
        response = self.client.invoke_model(
            modelId=self.model_id,
            body=body,
            contentType="application/json",
            accept="application/json",
        )
        result = json.loads(response["body"].read())
        return np.array(result["embedding"], dtype=np.float32)

    def embed_batch(self, texts: list[str]) -> np.ndarray:
        """Embed a batch of texts.

        Args:
            texts: List of texts to embed.

        Returns:
            Numpy array of shape (len(texts), dimension).
        """
        embeddings = []
        for text in texts:
            emb = self.embed(text)
            embeddings.append(emb)
        return np.array(embeddings, dtype=np.float32)


class TfidfEmbedder:
    """TF-IDF based embedding fallback for USE_LLM=0 mode."""

    def __init__(self, dimension: int = 1024):
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.vectorizer = TfidfVectorizer(max_features=dimension)
        self.dimension = dimension
        self.is_fitted = False

    def fit(self, texts: list[str]) -> None:
        """Fit the TF-IDF vectorizer on a corpus.

        Args:
            texts: List of texts to fit on.
        """
        self.vectorizer.fit(texts)
        self.is_fitted = True

    def embed(self, text: str) -> np.ndarray:
        """Embed a single text using TF-IDF.

        Args:
            text: The text to embed.

        Returns:
            Numpy array of shape (dimension,).
        """
        if not self.is_fitted:
            # If not fitted, create a simple hash-based embedding
            return self._hash_embed(text)

        sparse = self.vectorizer.transform([text])
        dense = sparse.toarray()[0]
        # Pad or truncate to dimension
        result = np.zeros(self.dimension, dtype=np.float32)
        result[:min(len(dense), self.dimension)] = dense[:self.dimension]
        return result

    def embed_batch(self, texts: list[str]) -> np.ndarray:
        """Embed a batch of texts using TF-IDF.

        Args:
            texts: List of texts to embed.

        Returns:
            Numpy array of shape (len(texts), dimension).
        """
        if not self.is_fitted:
            self.fit(texts)

        sparse = self.vectorizer.transform(texts)
        dense = sparse.toarray()
        # Pad or truncate to dimension
        result = np.zeros((len(texts), self.dimension), dtype=np.float32)
        cols = min(dense.shape[1], self.dimension)
        result[:, :cols] = dense[:, :cols]
        return result

    def _hash_embed(self, text: str) -> np.ndarray:
        """Simple hash-based embedding for unfitted state."""
        import hashlib
        h = hashlib.sha256(text.encode()).digest()
        arr = np.frombuffer(h * (self.dimension // 32 + 1), dtype=np.uint8)[:self.dimension]
        return arr.astype(np.float32) / 255.0


def get_embedder(use_llm: int, region: str = "us-east-1"):
    """Factory function to get the appropriate embedder.

    Args:
        use_llm: 1 for Bedrock, 0 for TF-IDF fallback.
        region: AWS region for Bedrock.

    Returns:
        Embedder instance.
    """
    if use_llm:
        return BedrockEmbedder(region=region)
    else:
        return TfidfEmbedder()
