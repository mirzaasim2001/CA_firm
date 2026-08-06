"""Knowledge assistant over the practice's own SOPs and reference material.

Retrieval currently uses Postgres full-text search, not vectors. That is a
deliberate starting point: Anthropic has no embeddings API, so semantic search
means adopting a second provider or hosting an embedding model, and FTS answers
most "what's the due date for X" / "what's our procedure for Y" questions today.
The `kb_chunk.embedding` column already exists, so switching is an indexing job,
not a migration.

The answer is always grounded: if nothing is retrieved, the model is not asked to
freelance - the caller gets `grounded=false` and a clear message. A confidently
wrong answer about a statutory deadline is worse than no answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import db
from . import llm

TOP_K = 6


@dataclass
class Passage:
    title: str
    citation: str | None
    content: str
    rank: float


SYSTEM = """You answer questions for staff at an Indian Chartered Accountancy \
practice, using ONLY the reference passages provided.

Rules:
- Answer strictly from the passages. If they don't cover it, say so plainly and \
stop - do not fall back on general knowledge.
- Cite the passage title for every substantive claim, inline, like [SOP: Bank \
reconciliation].
- Be direct and practical. Staff want the procedure or the number, not an essay.
- Statutory dates change by circular. When you state a deadline, add that it \
should be confirmed against the current notification.
- Never invent a section number, form number, or circular reference."""


# Words too common to help retrieval. Deliberately short - domain terms like
# "return", "due" and "file" carry real meaning here and must NOT be stripped.
STOPWORDS = {
    "the", "and", "for", "are", "what", "when", "where", "which", "who",
    "how", "why", "does", "did", "was", "were", "have", "has", "had", "our",
    "you", "your", "can", "should", "would", "with", "from", "that", "this",
    "there", "then", "than", "into", "about", "any", "all", "not", "but",
    "his", "her", "its", "their", "they", "them", "will", "shall", "may",
}


def build_tsquery(question: str) -> str:
    """Turn a natural-language question into an OR'd tsquery.

    `plainto_tsquery` ANDs every term, so a whole question almost never matches
    a chunk - which is how this silently returned nothing. OR'ing the terms and
    ordering by ts_rank gives recall, and rank still floats the passages that
    match the most terms to the top.
    """
    words = re.findall(r"[A-Za-z0-9]+", question.lower())
    terms = [w for w in words if len(w) > 2 and w not in STOPWORDS]
    # Deduplicate, keeping order, so rank isn't skewed by a repeated word.
    seen: set[str] = set()
    unique = [w for w in terms if not (w in seen or seen.add(w))]
    return " | ".join(unique)


async def retrieve(question: str, k: int = TOP_K) -> list[Passage]:
    tsquery = build_tsquery(question)
    if not tsquery:
        return []

    rows = await db.fetch(
        """
        SELECT d.title, d.citation, c.content,
               ts_rank(to_tsvector('english', c.content),
                       to_tsquery('english', $1)) AS rank
        FROM kb_chunk c
        JOIN kb_document d ON d.id = c.document_id
        WHERE to_tsvector('english', c.content) @@ to_tsquery('english', $1)
        ORDER BY rank DESC
        LIMIT $2
        """,
        tsquery,
        k,
    )
    return [Passage(**dict(r)) for r in rows]


async def answer(question: str) -> tuple[str, list[Passage], bool]:
    passages = await retrieve(question)

    if not passages:
        return (
            "I have nothing in the knowledge base covering that yet. Add the "
            "relevant SOP or reference material and ask again - I won't answer "
            "compliance questions from memory.",
            [],
            False,
        )

    context = "\n\n".join(
        f"[{p.title}]{f' ({p.citation})' if p.citation else ''}\n{p.content}"
        for p in passages
    )
    text = await llm.complete(
        system=SYSTEM,
        prompt=f"Reference passages:\n\n{context}\n\nQuestion: {question}",
        max_tokens=2048,
    )
    return text, passages, True


async def index_document(
    title: str, body: str, source: str | None = None, citation: str | None = None
) -> str:
    """Store a document and split it into retrievable chunks."""
    doc_id = await db.fetchval(
        """
        INSERT INTO kb_document (title, source, citation, body)
        VALUES ($1,$2,$3,$4) RETURNING id
        """,
        title, source, citation, body,
    )
    for i, chunk in enumerate(chunk_text(body)):
        await db.execute(
            """
            INSERT INTO kb_chunk (document_id, chunk_index, content)
            VALUES ($1,$2,$3)
            ON CONFLICT (document_id, chunk_index) DO UPDATE SET content = EXCLUDED.content
            """,
            doc_id, i, chunk,
        )
    return str(doc_id)


def chunk_text(body: str, target: int = 1200, overlap: int = 150) -> list[str]:
    """Paragraph-aware chunking with a little overlap so a procedure split across
    a boundary is still retrievable from either side."""
    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(current) + len(para) + 2 <= target:
            current = f"{current}\n\n{para}" if current else para
            continue
        if current:
            chunks.append(current)
            current = (current[-overlap:] + "\n\n" + para) if overlap else para
        else:
            # A single paragraph longer than the target - hard split it.
            for i in range(0, len(para), target):
                chunks.append(para[i : i + target])
            current = ""

    if current:
        chunks.append(current)
    return chunks or [body]
