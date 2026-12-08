from app.rag.retriever import search_policy

for q in [
    "Who can approve an order worth Rs 1,453,600?",
    "Supplier reliability score is 0.75",
    "Delivery will take 25 days",
]:
    print("\nQ:", q)
    for hit in search_policy(q, k=2):
        print(f"  {hit['clause_id']}  distance={hit['distance']:.3f}")

        