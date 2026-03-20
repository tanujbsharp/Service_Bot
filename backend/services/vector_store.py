"""FAISS vector store for similarity search."""

import os
import logging
import numpy as np
import faiss

logger = logging.getLogger(__name__)


class VectorStore:
    """FAISS-based vector store with on-disk persistence."""

    def __init__(self, kb_id: str, dimension: int = 1024):
        self.kb_id = kb_id
        self.dimension = dimension
        self.index: faiss.IndexFlatIP | None = None
        self.chunk_ids: list[str] = []
        self._base_dir = os.path.join(os.path.dirname(__file__), "..", "uploads", kb_id)

    @property
    def index_path(self) -> str:
        return os.path.join(self._base_dir, "faiss.index")

    @property
    def ids_path(self) -> str:
        return os.path.join(self._base_dir, "chunk_ids.txt")

    def build_index(self, embeddings: np.ndarray, chunk_ids: list[str]) -> None:
        """Build a FAISS index from embeddings.

        Args:
            embeddings: Numpy array of shape (n, dimension).
            chunk_ids: List of chunk IDs corresponding to each embedding.
        """
        # Normalize for cosine similarity (using inner product on normalized vectors)
        faiss.normalize_L2(embeddings)
        self.index = faiss.IndexFlatIP(self.dimension)
        self.index.add(embeddings)
        self.chunk_ids = chunk_ids
        logger.info("Built FAISS index with %d vectors for KB %s", len(chunk_ids), self.kb_id)

    def save(self) -> None:
        """Save the FAISS index and chunk IDs to disk."""
        os.makedirs(self._base_dir, exist_ok=True)
        if self.index is not None:
            faiss.write_index(self.index, self.index_path)
            with open(self.ids_path, "w") as f:
                f.write("\n".join(self.chunk_ids))
            logger.info("Saved FAISS index to %s", self.index_path)

    def load(self) -> bool:
        """Load the FAISS index from disk.

        Returns:
            True if loaded successfully, False otherwise.
        """
        if not os.path.exists(self.index_path) or not os.path.exists(self.ids_path):
            return False

        self.index = faiss.read_index(self.index_path)
        with open(self.ids_path, "r") as f:
            self.chunk_ids = [line.strip() for line in f.readlines() if line.strip()]

        logger.info("Loaded FAISS index with %d vectors for KB %s", len(self.chunk_ids), self.kb_id)
        return True

    def search(self, query_embedding: np.ndarray, top_k: int = 5) -> list[tuple[str, float]]:
        """Search for similar chunks.

        Args:
            query_embedding: Query embedding of shape (dimension,).
            top_k: Number of results to return.

        Returns:
            List of (chunk_id, score) tuples sorted by relevance.
        """
        if self.index is None:
            if not self.load():
                return []

        # Normalize query
        query = query_embedding.reshape(1, -1).astype(np.float32)
        faiss.normalize_L2(query)

        k = min(top_k, self.index.ntotal)
        if k == 0:
            return []

        scores, indices = self.index.search(query, k)

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or idx >= len(self.chunk_ids):
                continue
            results.append((self.chunk_ids[idx], float(score)))

        return results
