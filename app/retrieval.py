"""Keyword (BM25) search over the policy documents, one chunk per section."""
import math
import re
from collections import Counter
from pathlib import Path

POLICY_DIR = Path(__file__).parent / "policies"
STOP = set("a an the is are was be to of in on for and or if it i my me do does can what how when with "
           "you your we our this that from have has there any about will would get long take much many".split())


def _words(text):
    return [w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def _load():
    chunks = []
    for path in sorted(POLICY_DIR.glob("*.md")):
        title, *sections = re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)
        title = title.strip("# \n")
        for block in sections:
            head, body = block.split("\n", 1)
            section = head.split()[0]
            chunks.append({"cite": f"{title} {section}", "text": body.strip(),
                           "words": _words(f"{title} {head} {body}")})
    return chunks


CHUNKS = _load()
_DF = Counter(w for c in CHUNKS for w in set(c["words"]))
_AVG = sum(len(c["words"]) for c in CHUNKS) / len(CHUNKS)


# Customers say "how long". The policy says "time".
SAME = {"how long": "time", "when will": "time", "timeline": "time"}


def search(query: str, k: int = 4) -> list:
    query = query.lower()
    for said, written in SAME.items():
        query = re.sub(rf"\b{said}\b", written, query)
    results = []
    for c in CHUNKS:
        tf, score = Counter(c["words"]), 0.0
        for w in set(_words(query)):
            if tf[w]:
                idf = math.log(1 + (len(CHUNKS) - _DF[w] + 0.5) / (_DF[w] + 0.5))
                score += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(c["words"]) / _AVG))
        if score > 0:
            wanted = set(_words(query))
            coverage = len(wanted & set(c["words"])) / len(wanted)
            results.append({"cite": c["cite"], "text": c["text"], "score": round(score, 2), "coverage": round(coverage, 2)})
    return sorted(results, key=lambda r: -r["score"])[:k]
