"""Scientific PYQ repetition analysis using scikit-learn TF-IDF & Cosine Similarity."""

import re
from collections import defaultdict
from typing import Dict, List, Optional, Tuple
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from models import PYQ, PYQClusterOverride

FILLER_PHRASES = [
    r"\bwhat\s+do\s+you\s+(?:mean|understand)\s+by\b",
    r"\bexplain\s+the\s+term\b",
    r"\bwrite\s+(?:an?\s+)?(?:short\s+notes?\s+(?:on|of)|algorithm\s+(?:for|of)|c\s+program\s+to)\b",
    r"\bdiscuss\s+advantages\s+and\s+disadvantages\s+of\b",
    r"\bdifferentiate\s+between\b",
    r"\bwrite\s+the\s+difference\s+between\b",
    r"\bwith\s+(?:suitable\s+)?(?:diagram|diagrams|example|examples|neat\s+sketch)\b",
    r"\bin\s+(?:brief|detail)\b",
    r"\bfor\s+the\s+following(?:\s+sequence|\s+list|\s+expression|\s+graph)?\b",
    r"\bstarting\s+with\s+empty\s+tree\b",
]

ACRONYM_MAP = {
    "bst": "binary search tree",
    "mst": "minimum spanning tree",
    "dll": "doubly linked list",
    "sll": "singly linked list",
    "pcb": "process control block",
    "tlb": "translation lookaside buffer",
    "2pl": "two phase locking",
    "fifo": "first in first out page replacement",
    "lru": "least recently used page replacement",
    "avl": "avl height balanced tree",
    "dfs": "depth first search",
    "bfs": "breadth first search",
    "os": "operating system",
    "dbms": "database management system",
    "bcnf": "boyce codd normal form",
}

GENERIC_DOMAIN_NOISE = {
    "explain", "define", "write", "short", "notes", "discuss", "example",
    "examples", "brief", "detail", "draw", "diagram", "give", "state",
    "compare", "contrast", "using", "method", "methods", "system", "types",
    "different", "various", "suitable", "following", "construct", "sequence",
}


def _stem_token(tok: str) -> str:
    """Lightweight deterministic academic suffix stemmer for TF-IDF precision."""
    if len(tok) <= 4:
        return tok
    if tok.endswith("ation") and len(tok) > 7:
        return tok[:-5]
    if tok.endswith("ing") and len(tok) > 5:
        base = tok[:-3]
        return base + "e" if base.endswith(("at", "iv", "us")) else base
    if tok.endswith("ies") and len(tok) > 5:
        return tok[:-3] + "y"
    if tok.endswith("ed") and len(tok) > 4:
        return tok[:-2]
    if tok.endswith("s") and not tok.endswith(("ss", "us")) and len(tok) > 4:
        return tok[:-1]
    return tok


def _canonicalize_question(text: str) -> str:
    """Normalize question phrasing, expand CSE acronyms, stem words, and strip numeric literals."""
    s = (text or "").lower()
    for pat in FILLER_PHRASES:
        s = re.sub(pat, " ", s)
    s = re.sub(r"\b\d+(?:\s*,\s*\d+){2,}\b", " ", s)
    s = re.sub(r"\b[a-z]\s*[:=]\s*[a-z0-9\s\+\-\*\/\^\(\)]+", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    tokens = []
    for tok in s.split():
        if tok.isdigit() and len(tok) <= 3:
            continue
        expanded = ACRONYM_MAP.get(tok, tok)
        for sub in expanded.split():
            tokens.append(_stem_token(sub))
    return " ".join(tokens).strip() or text.lower()


def _meaningful_tokens(canonical: str) -> set:
    return {
        tok
        for tok in canonical.split()
        if len(tok) >= 3 and tok not in GENERIC_DOMAIN_NOISE
    }


def compute_pyq_repetition_map(
    pyqs: List, overrides: Optional[Dict[Tuple[int, int], str]] = None
) -> Dict[int, Dict]:
    """
    Cluster PYQs strictly within each (semester, subject) bucket using dual-channel TF-IDF
    and Cosine Similarity graph clustering, applying any manual link/unlink overrides.
    """
    by_bucket: Dict[Tuple, List] = defaultdict(list)
    for item in pyqs:
        sem_key = getattr(item, "semester_id", None) or getattr(item, "semester", 0)
        subj_key = getattr(item, "subject_id", None) or getattr(item, "subject_code", "")
        by_bucket[(sem_key, subj_key)].append(item)

    if overrides is None:
        overrides = {}

    result: Dict[int, Dict] = {}

    for _bucket_key, items in by_bucket.items():
        n = len(items)
        if n == 0:
            continue
        if n == 1:
            q = items[0]
            result[q.id] = {
                "frequency": 1,
                "occurrence_count": 1,
                "years": [q.year],
                "is_repeated": False,
                "similarity_percent": 100,
                "label": f"Asked in {q.year}",
                "cluster_id": q.id,
            }
            continue

        corpus = [_canonicalize_question(q.question_text) for q in items]
        token_sets = [_meaningful_tokens(c) for c in corpus]

        try:
            vec_word = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
            mat_word = vec_word.fit_transform(corpus)
            sim_word = cosine_similarity(mat_word)
        except ValueError:
            sim_word = np.eye(n)

        try:
            vec_char = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
            mat_char = vec_char.fit_transform(corpus)
            sim_char = cosine_similarity(mat_char)
        except ValueError:
            sim_char = np.eye(n)

        combined_sim = 0.68 * sim_word + 0.32 * sim_char

        adj = np.zeros((n, n), dtype=np.int8)
        for i in range(n):
            adj[i, i] = 1
            for j in range(i + 1, n):
                id_a, id_b = min(items[i].id, items[j].id), max(items[i].id, items[j].id)
                ov = overrides.get((id_a, id_b))
                if ov == "unlink":
                    continue
                if ov == "link":
                    adj[i, j] = 1
                    adj[j, i] = 1
                    continue

                if items[i].paper_id == items[j].paper_id:
                    continue

                s_val = float(combined_sim[i, j])
                w_val = float(sim_word[i, j])
                shared_tokens = len(token_sets[i] & token_sets[j])
                same_ckey = bool(
                    getattr(items[i], "concept_key", None)
                    and getattr(items[j], "concept_key", None)
                    and items[i].concept_key == items[j].concept_key
                    and items[i].concept_key != "general_concept"
                )
                # Prevent false matches from just 1-2 common filler words
                auto_match = (
                    (s_val >= 0.44 and w_val >= 0.28 and (shared_tokens >= 2 or s_val >= 0.62))
                    or (same_ckey and s_val >= 0.34 and shared_tokens >= 2)
                )
                if auto_match:
                    adj[i, j] = 1
                    adj[j, i] = 1

        _n_comp, labels = connected_components(csgraph=csr_matrix(adj), directed=False, return_labels=True)

        clusters: Dict[int, List[int]] = defaultdict(list)
        for idx, cid in enumerate(labels):
            clusters[int(cid)].append(idx)

        for idx_list in clusters.values():
            cluster_qs = [items[idx] for idx in idx_list]
            years = sorted({q.year for q in cluster_qs if q.year}, reverse=True)
            distinct_papers = len({q.paper_id for q in cluster_qs})
            freq = max(len(years), distinct_papers)
            is_repeated = freq >= 2

            if len(idx_list) > 1:
                pair_sims = [
                    float(combined_sim[idx_list[a], idx_list[b]])
                    for a in range(len(idx_list))
                    for b in range(a + 1, len(idx_list))
                ]
                sim_pct = max(50, min(99, int(round((sum(pair_sims) / len(pair_sims)) * 100))))
            else:
                sim_pct = 100

            years_str = ", ".join(str(y) for y in years) if years else "Unknown"
            label = f"Asked {freq}\u00d7: {years_str}" if is_repeated else f"Asked in {years_str}"
            canonical_cid = min(q.id for q in cluster_qs)

            for q in cluster_qs:
                result[q.id] = {
                    "frequency": freq,
                    "occurrence_count": len(cluster_qs),
                    "years": years,
                    "is_repeated": is_repeated,
                    "similarity_percent": sim_pct,
                    "label": label,
                    "cluster_id": canonical_cid,
                }

    return result


def _load_db_overrides(user_id: Optional[int] = None, semester_id: Optional[int] = None) -> Dict[Tuple[int, int], str]:
    q = PYQClusterOverride.query
    if user_id is not None:
        from sqlalchemy import or_
        q = q.filter(or_(PYQClusterOverride.user_id == user_id, PYQClusterOverride.user_id.is_(None)))
    if semester_id is not None:
        q = q.filter_by(semester_id=semester_id)
    out: Dict[Tuple[int, int], str] = {}
    for ov in q.all():
        a, b = min(ov.pyq_id_a, ov.pyq_id_b), max(ov.pyq_id_a, ov.pyq_id_b)
        out[(a, b)] = ov.action
    return out


def get_top_repeated_topics(
    subject_code: str = None,
    limit: int = 12,
    repeated_only: bool = False,
    guest_ws: Dict = None,
    semester: int = None,
    semester_id: int = None,
    subject_id: int = None,
    user_id: int = None,
) -> List[Dict]:
    """Return PYQ clusters strictly scoped by semester & subject, sorted by frequency and recency."""
    overrides: Dict[Tuple[int, int], str] = {}
    if guest_ws is not None:
        from types import SimpleNamespace

        items = [
            SimpleNamespace(**q)
            for q in guest_ws.get("pyqs", [])
            if (not subject_code or q.get("subject_code") == subject_code)
            and (semester is None or q.get("semester") == int(semester))
        ]
        for ov in guest_ws.get("cluster_overrides", []):
            a, b = min(ov["pyq_id_a"], ov["pyq_id_b"]), max(ov["pyq_id_a"], ov["pyq_id_b"])
            overrides[(a, b)] = ov["action"]
    else:
        query = PYQ.query
        if user_id is not None and semester_id is not None:
            from sqlalchemy import or_
            query = query.filter(or_(PYQ.user_id == user_id, PYQ.user_id.is_(None)))
        elif user_id is not None:
            query = query.filter(PYQ.user_id == user_id)
        else:
            query = query.filter(False)
        if subject_id is not None:
            query = query.filter_by(subject_id=int(subject_id))
        elif subject_code:
            query = query.filter_by(subject_code=subject_code)
        if semester_id is not None:
            query = query.filter_by(semester_id=int(semester_id))
        elif semester is not None:
            query = query.filter_by(semester=int(semester))
        items = query.all()
        overrides = _load_db_overrides(user_id=user_id, semester_id=semester_id)
    if not items:
        return []

    rep_map = compute_pyq_repetition_map(items, overrides=overrides)
    clusters_by_cid: Dict[int, List] = defaultdict(list)
    for q in items:
        clusters_by_cid[rep_map[q.id]["cluster_id"]].append(q)

    summaries: List[Tuple[int, int, Dict]] = []
    for _cid, group in clusters_by_cid.items():
        group.sort(key=lambda x: (-(x.year or 0), x.id))
        head = group[0]
        meta = rep_map[head.id]
        if repeated_only and not meta["is_repeated"]:
            continue

        marks_vals = sorted({q.marks for q in group if q.marks is not None})
        unit_vals = sorted({q.unit for q in group if q.unit is not None})

        summaries.append(
            (
                meta["frequency"],
                head.year or 0,
                {
                    "pyq_id": head.id,
                    "subject_id": getattr(head, "subject_id", None),
                    "subject_code": head.subject_code,
                    "subject_name": head.subject_name,
                    "semester": head.semester,
                    "semester_id": getattr(head, "semester_id", None),
                    "topic": head.topic,
                    "concept_key": head.concept_key,
                    "marks": head.marks,
                    "marks_list": marks_vals,
                    "unit": head.unit,
                    "units_list": unit_vals,
                    "frequency": meta["frequency"],
                    "similarity_percent": meta["similarity_percent"],
                    "years": meta["years"],
                    "is_repeated": meta["is_repeated"],
                    "label": meta["label"],
                    "sample_question": head.question_text,
                    "variants": [
                        {
                            "id": q.id,
                            "year": q.year,
                            "marks": q.marks,
                            "unit": q.unit,
                            "question_text": q.question_text,
                        }
                        for q in group
                    ],
                },
            )
        )

    summaries.sort(key=lambda x: (x[0], x[1], x[2]["similarity_percent"]), reverse=True)
    return [item for _freq, _yr, item in summaries[:limit]]
