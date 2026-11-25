import os
from typing import List, Dict, Any, Optional
import chromadb
from app.config import settings

CHROMA_COLLECTION_NAME = "policies"

class ChromaManager:
    def __init__(self, persist_path: Optional[str] = None):
        self.persist_path = persist_path or settings.CHROMA_PATH
        os.makedirs(self.persist_path, exist_ok=True)
        self.client = chromadb.PersistentClient(path=self.persist_path)
        self._ensure_collection()

    def _ensure_collection(self):
        try:
            coll = self.client.get_collection(name=CHROMA_COLLECTION_NAME)
            # Check if embedding model changed
            stored_model = coll.metadata.get("embedding_model") if coll.metadata else None
            if stored_model and stored_model != settings.GEMINI_EMBED_MODEL:
                print(f"[ChromaManager] Embedding model changed ({stored_model} -> {settings.GEMINI_EMBED_MODEL}). Resetting collection.")
                self.client.delete_collection(name=CHROMA_COLLECTION_NAME)
                self.collection = self.client.create_collection(
                    name=CHROMA_COLLECTION_NAME,
                    metadata={"hnsw:space": "cosine", "embedding_model": settings.GEMINI_EMBED_MODEL}
                )
            else:
                self.collection = coll
        except Exception:
            self.collection = self.client.create_collection(
                name=CHROMA_COLLECTION_NAME,
                metadata={"hnsw:space": "cosine", "embedding_model": settings.GEMINI_EMBED_MODEL}
            )

    def count(self) -> int:
        return self.collection.count()

    def upsert_chunks(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict[str, Any]]
    ):
        if not ids:
            return
        self.collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas
        )

    def delete_by_file_name(self, file_name: str):
        try:
            self.collection.delete(where={"file_name": file_name})
        except Exception as e:
            print(f"[ChromaManager] delete_by_file_name error: {e}")

    def delete_by_article_id(self, article_id: str):
        try:
            self.collection.delete(where={"article_id": article_id})
        except Exception as e:
            print(f"[ChromaManager] delete_by_article_id error: {e}")

    def query(
        self,
        query_embedding: List[float],
        n_results: int = 4,
        where: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        count = self.collection.count()
        if count == 0:
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}
        actual_n = min(n_results, count)
        kwargs = {
            "query_embeddings": [query_embedding],
            "n_results": actual_n
        }
        if where:
            kwargs["where"] = where
        return self.collection.query(**kwargs)

    def reset(self):
        try:
            self.client.delete_collection(name=CHROMA_COLLECTION_NAME)
        except Exception:
            pass
        self._ensure_collection()

chroma_mgr = ChromaManager()
