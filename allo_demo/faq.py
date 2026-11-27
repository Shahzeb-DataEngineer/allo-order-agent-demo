"""RAG-style product FAQ lookup for the ALLO demo.

No LLM, no network, no external service. The knowledge base is a
small local list of short help articles about returns, refunds,
delivery, warranty and Salla and Zid orders in a Saudi retail
context. search_faq() scores each article against the query by
keyword overlap and returns the top matches.

This is the retrieval half of RAG: find the right article first,
then an agent can quote it instead of guessing. The generation half
is deliberately left out, so the demo never invents an answer. If
nothing matches, it returns an empty list and the caller says so
in plain words.

The lookup never touches the orders database and never invents an
order ID. A query that mentions an order ID gets help articles
only, never order data.
"""
import re

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "do", "does", "did",
    "how", "what", "when", "where", "why", "who", "can", "could",
    "i", "me", "my", "we", "you", "your", "please", "to", "of",
    "in", "on", "for", "and", "or", "with", "about", "it", "this",
    "that", "there", "here", "get", "got", "have", "has", "am",
}

DOCS = [
    {
        "id": "returns-window",
        "title": "How to return an item",
        "keywords": ["return", "returns", "returning", "send", "back"],
        "text": (
            "You can return an item within 14 days of delivery. "
            "The item must be unused and in its original box. "
            "Start a return from your order page and we collect it "
            "from your address in Riyadh, Jeddah or Dammam."
        ),
    },
    {
        "id": "refund-timing",
        "title": "When will my refund arrive",
        "keywords": ["refund", "refunds", "money", "back", "paid", "payment"],
        "text": (
            "Once we receive your return, the refund is approved "
            "within 2 working days. The money reaches your card or "
            "bank account in 3 to 5 working days. Mada and Visa "
            "refunds can take one extra day."
        ),
    },
    {
        "id": "refund-amount",
        "title": "How much will I be refunded",
        "keywords": ["refund", "amount", "partial", "full", "total", "price"],
        "text": (
            "A full refund is the full order total in SAR. A partial "
            "refund is only for the items you returned. Delivery fees "
            "are refunded only if the order arrived damaged or wrong."
        ),
    },
    {
        "id": "delivery-time",
        "title": "How long does delivery take",
        "keywords": ["delivery", "deliver", "shipping", "arrive", "arrives", "long"],
        "text": (
            "Delivery in Riyadh takes 1 to 2 working days. Jeddah, "
            "Dammam and Makkah take 2 to 3 working days. Other cities "
            "take 3 to 5 working days. Orders placed before 2pm ship "
            "the same day."
        ),
    },
    {
        "id": "track-order",
        "title": "How to track my order",
        "keywords": ["track", "tracking", "status", "where", "shipped", "delivered"],
        "text": (
            "You can track your order with your order ID. The status "
            "moves from processing to shipped and then delivered. "
            "Share the order ID on the call and the agent reads the "
            "live status from the system."
        ),
    },
    {
        "id": "exchange-item",
        "title": "How to exchange an item for another size",
        "keywords": ["exchange", "swap", "replace", "size", "different", "wrong"],
        "text": (
            "You can exchange an item within 14 days of delivery. "
            "Pick the new size or colour and we check stock first. "
            "If the new item is out of stock, the exchange is refused "
            "and you can choose a refund instead."
        ),
    },
    {
        "id": "warranty-tv",
        "title": "TV warranty and faulty items",
        "keywords": ["warranty", "faulty", "broken", "damaged", "tv", "screen"],
        "text": (
            "TVs and phones carry a 1 year warranty from the brand. "
            "If your item arrives faulty or damaged, report it within "
            "7 days with a photo. We replace it or refund the full "
            "amount, and we pay the return delivery."
        ),
    },
    {
        "id": "salla-orders",
        "title": "Orders placed on Salla",
        "keywords": ["salla", "store", "website", "online", "order"],
        "text": (
            "Orders placed on a Salla store sync to our system as "
            "soon as they are paid. The order ID, items, total in "
            "SAR and delivery address come from Salla, so the agent "
            "always reads the same order the store sees."
        ),
    },
    {
        "id": "zid-orders",
        "title": "Orders placed on Zid",
        "keywords": ["zid", "store", "website", "online", "order"],
        "text": (
            "Orders placed on a Zid store sync to our system as soon "
            "as they are paid. The order ID, items, total in SAR and "
            "delivery address come from Zid, so the agent always "
            "reads the same order the store sees."
        ),
    },
    {
        "id": "cancel-order",
        "title": "How to cancel an order",
        "keywords": ["cancel", "cancellation", "stop", "processing"],
        "text": (
            "You can cancel an order while it is still processing. "
            "Once it is shipped, cancellation is no longer possible "
            "and you need to return it after delivery instead."
        ),
    },
    {
        "id": "cash-on-delivery",
        "title": "Cash on delivery and payment options",
        "keywords": ["cash", "delivery", "pay", "payment", "mada", "visa", "apple"],
        "text": (
            "We accept Mada, Visa, Mastercard and Apple Pay. Cash on "
            "delivery is available in Riyadh and Jeddah only, up to "
            "1000 SAR per order. Paying by card is faster for refunds."
        ),
    },
    {
        "id": "add-on-reorder",
        "title": "How to add an item or re-order",
        "keywords": ["add", "addon", "reorder", "re-order", "again", "extra"],
        "text": (
            "To add an item to an order that is still processing, ask "
            "the agent before it ships. To re-order, share the old "
            "order ID and the agent checks stock and places the same "
            "items again at the current price."
        ),
    },
]


def _tokens(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if w not in STOPWORDS]


def _score(query_tokens, doc):
    score = 0
    title_tokens = set(_tokens(doc["title"]))
    keyword_tokens = set(doc["keywords"])
    text_tokens = set(_tokens(doc["text"]))
    for token in query_tokens:
        if token in title_tokens:
            score += 3
        if token in keyword_tokens:
            score += 2
        if token in text_tokens:
            score += 1
    return score


def search_faq(query, top_n=2):
    """Return the top matching help articles for a query.

    Each result has id, title, text and score. Returns an empty list
    when nothing matches, so the caller can say so instead of
    guessing. Never returns order data and never invents an order ID.
    """
    if not query or not query.strip():
        return []
    query_tokens = _tokens(query)
    if not query_tokens:
        return []
    scored = []
    for doc in DOCS:
        score = _score(query_tokens, doc)
        if score > 0:
            scored.append({
                "id": doc["id"],
                "title": doc["title"],
                "text": doc["text"],
                "score": score,
            })
    scored.sort(key=lambda item: (-item["score"], item["id"]))
    return scored[:top_n]
