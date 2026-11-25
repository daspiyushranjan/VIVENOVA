import sys
from app.rag.retriever import retrieve_detailed, format_context
from app.services.llm.factory import get_llm_provider

SYSTEM_PROMPT = """You are DeskPilot, an autonomous customer support desk assistant for Threadora fashion store.
Your job is to answer customer questions accurately and strictly based on the provided policy documents.

Guidelines:
1. Grounding: Answer strictly using facts and rules stated in the provided policy excerpts. Never invent or assume store policies.
2. Citations: Every key statement must cite the source in brackets, e.g. [Threadora_Shipping_and_Delivery_Policy.pdf, p. 2] or [Threadora_Warranty_Policy.pdf, p. 1].
3. Multilingual / Register: Reply in the same language and tone as the customer's question. If the user asks in Hinglish (colloquial Hindi-English mix), answer in friendly, natural Hinglish. If in English, answer in polite, clear English.
4. If the provided context does not contain enough information to answer definitively, say so clearly."""

def ask(question: str):
    res = retrieve_detailed(question, k=4)
    print("=" * 60)
    print(f"Question: {res['query']}")
    if res.get('normalized_query') and res['normalized_query'] != res['query']:
        print(f"Normalized Search Query: {res['normalized_query']}")
    print(f"Detected Language: {res['detected_language']}")
    print(f"Top Score: {res['top_score']:.4f}")
    print(f"Answerable: {res['answerable']}")
    print("-" * 60)
    print("Retrieved Citations:")
    for i, c in enumerate(res['citations'], 1):
        print(f"  [{i}] ({c.score:.4f}) {c.file_name} (Page {c.page_number}, '{c.section}')")
        print(f"      Snippet: {c.snippet[:120]}...")
    print("-" * 60)

    if not res["answerable"]:
        print("\nAnswer: I do not have enough information in the policies to answer that.")
        if res["citations"]:
            print(f"(Top snippet: {res['citations'][0].snippet[:150]}...)")
        print("=" * 60)
        return

    context = format_context(res["citations"])
    llm = get_llm_provider()
    user_prompt = f"Policy Context:\n{context}\n\nCustomer Question: {question}\n\nAnswer:"
    
    answer = llm.generate_chat(
        messages=[{"role": "user", "content": user_prompt}],
        system_instruction=SYSTEM_PROMPT
    )
    print(f"\nAnswer:\n{answer}")
    print("=" * 60)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m app.scripts.ask \"<your question>\"")
        sys.exit(1)
    q = " ".join(sys.argv[1:])
    ask(q)
