import chromadb
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.config import EMBEDDING_MODEL, CHROMA_PATH

_embedder = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)


def search_policy(question: str, k: int = 4) -> list[dict]:
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = client.get_collection("policy")
    result = collection.query(
        query_embeddings=[_embedder.embed_query(question)], n_results=k
    )
    return [
        {"clause_id": meta["clause_id"], "text": doc, "distance": dist}
        for doc, meta, dist in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0]
        )
    ]