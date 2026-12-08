import re
from pathlib import Path

import chromadb
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.config import EMBEDDING_MODEL, CHROMA_PATH, POLICY_PATH


def load_clauses(path: str) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8")
    clauses = []
    for part in re.split(r"(?m)^## ", text)[1:]:        # skip the title before the first ##
        heading, _, body = part.partition("\n")
        clause_id, _, title = heading.partition(":")
        clauses.append({
            "clause_id": clause_id.strip(),
            "title": title.strip(),
            "text": f"{clause_id.strip()}: {title.strip()}\n{body.strip()}",
        })
    return clauses


def ingest() -> None:
    clauses = load_clauses(POLICY_PATH)
    embedder = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)
    vectors = embedder.embed_documents([c["text"] for c in clauses])

    client = chromadb.PersistentClient(path=CHROMA_PATH)
    try:
        client.delete_collection("policy")               # rebuild from scratch each time
    except Exception:
        pass
    collection = client.create_collection("policy", metadata={"hnsw:space": "cosine"})
    collection.add(
        ids=[c["clause_id"] for c in clauses],
        documents=[c["text"] for c in clauses],
        embeddings=vectors,
        metadatas=[{"clause_id": c["clause_id"], "title": c["title"]} for c in clauses],
    )
    print(f"Ingested {len(clauses)} clauses into Chroma.")


if __name__ == "__main__":
    ingest()