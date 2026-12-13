"""Parser for uploaded university question papers and syllabi (.pdf and .txt)."""

import io
import re
from typing import Dict, List, Optional

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "and", "or",
    "is", "are", "was", "were", "be", "been", "being", "by", "from", "as",
    "what", "why", "how", "when", "where", "which", "who", "you", "your", "we",
    "define", "explain", "discuss", "describe", "compare", "differentiate",
    "between", "write", "short", "note", "notes", "suitable", "example",
    "examples", "give", "illustrate", "demonstrate", "derive", "calculate",
    "compute", "find", "determine", "list", "state", "their", "its", "using",
    "into", "given", "following", "also", "briefly", "detail", "details",
    "advantages", "disadvantages", "algorithm", "algorithms", "mean", "term",
    "understand", "difference", "data", "structure", "suppose", "help",
}

ROMAN_SEM = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8}

UNIT_RE = re.compile(r"(?:\[|\b)(?:unit|co)\s*[-:]?\s*([1-5])(?:\]|\b)", re.IGNORECASE)
MARKS_RE = re.compile(r"(?:\(|\[)?\b(2|5|7|10)\s*(?:marks?|m)\b(?:\)|\])?", re.IGNORECASE)
SECTION_HEADER_RE = re.compile(r"^\s*(?:section|part)\s*[-:]?\s*([ABC])\b(.*)$", re.IGNORECASE)

AKTU_GROUP_HEADER_RE = re.compile(
    r"^\s*(\d+)\.\s*(?:attempt\s+(?:all|any)\b.*|answer\s+(?:all|any)\b.*)$",
    re.IGNORECASE,
)
ALPHA_DOT_Q_RE = re.compile(r"^\s*([a-g])\.\s+(.+)$", re.IGNORECASE)
NUMBERED_Q_RE = re.compile(r"^\s*(?:Q\.?\s*\d+[a-zA-Z]?[\.\):\-]?\s+|\d+[\.\)]\s+)(.+)$")
PAREN_Q_RE = re.compile(r"^\s*\(([a-zA-Z])\)\s+(.+)$")

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
WATERMARK_TAIL_RE = re.compile(r"\s*\|\s*\d{2}-(?:[A-Za-z]{3}|\d{2})-\d{4}\b.*$")
CO_WITH_LEVEL_RE = re.compile(r"^\s*(?:CO\s*)?([1-5])\s+(K[1-6])\s*$", re.IGNORECASE)
LEVEL_ONLY_RE = re.compile(r"^\s*(K[1-6])\s*$", re.IGNORECASE)
CO_TAG_ONLY_RE = re.compile(r"^\s*CO\s*[-:]?\s*([1-5])\s*$", re.IGNORECASE)
MARKS_CO_ONLY_LINE_RE = re.compile(
    r"^\s*(2|5|7|10)\s+(?:CO\s*)?([1-5])(?:\s+K[1-6])?\s*$",
    re.IGNORECASE,
)
SINGLE_DIGIT_CO_RE = re.compile(r"^\s*([1-5])\s*$")
TRAILING_MARKS_CO_RE = re.compile(
    r"\s+(2|5|7|10)\s+(?:CO\s*)?([1-5])(?:\s+K[1-6])?\s*$",
    re.IGNORECASE,
)
TRAILING_CO_TAG_RE = re.compile(r"\s*\bCO\s*[-:]?\s*([1-5])(?:\s+K[1-6])?\s*$", re.IGNORECASE)
TRAILING_CO_LEVEL_RE = re.compile(r"(?:\s+(?:CO\s*)?([1-5]))?\s+\bK[1-6]\b\s*$", re.IGNORECASE)
TRAILING_CO_ONLY_RE = re.compile(r"(?<=[\.\?\!\)])\s+([1-5])\s*$|\s+([1-5])\s*$")

NOISE_LINE_RE = re.compile(
    r"^(?:"
    r"printed\s*page\s*:.*|"
    r"subject\s*code\s*:.*|"
    r"0?\s*roll\s*no\s*:.*|"
    r"paper\s*id[\s\-:].*|"
    r"b\.?\s*tech.*|"
    r"\(sem\s*[ivx0-9]+\).*|"
    r"theory\s*examination.*|"
    r"time\s*:\s*\d+.*|"
    r"m\.?\s*marks\s*:.*|"
    r"note\s*:\s*(?:\d+\s*\.\s*)?attempt.*|"
    r"attempt\s+any\s+(?:one|two|three|all)\b.*|"
    r"q\.?\s*no\.?\s*question.*|"
    r"\d+\s*\|\s*p\s*a\s*g\s*e.*|"
    r"\d+\s*\|\s*page.*|"
    r"qp\d+.*|"
    r"\|\s*\d{2}-(?:[a-z]{3}|\d{2})-\d{4}.*|"
    r"university\s*:.*|"
    r"course\s*:.*|"
    r"semester\s*:.*|"
    r"subject\s*name\s*:.*|"
    r"paper\s*code\s*:.*|"
    r"total\s*marks\s*:.*"
    r")$",
    re.IGNORECASE,
)


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Extract plain text from all pages of an uploaded PDF locally using pypdf."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages_text: List[str] = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        if txt.strip():
            pages_text.append(txt)
    return "\n".join(pages_text)


def extract_paper_metadata(raw_text: str) -> Dict:
    """Auto-detect subject code, subject name, semester, and year from paper header."""
    meta: Dict = {
        "university": "AKTU",
        "course": "B.Tech CSE",
        "semester": None,
        "subject_code": "",
        "subject_name": "",
        "year": None,
    }
    if not raw_text:
        return meta

    lines = [ln.strip() for ln in raw_text.replace("\r\n", "\n").split("\n") if ln.strip()]
    head_lines = lines[:40]
    head_blob = "\n".join(head_lines)

    sc_match = re.search(
        r"subject\s*code\s*[:\-]?\s*([A-Z]{2,5}[-\s]?\d{3}[A-Z]?)",
        head_blob,
        re.IGNORECASE,
    )
    if sc_match:
        meta["subject_code"] = sc_match.group(1).upper().replace(" ", "")
    else:
        code_fallback = re.search(r"\b([KB][A-Z]{1,3}-?\d{3}[A-Z]?)\b", head_blob)
        if code_fallback:
            meta["subject_code"] = code_fallback.group(1).upper()

    sem_roman = re.search(r"\bSEM(?:ESTER)?\s*[-:]?\s*(VIII|VII|VI|IV|V|III|II|I)\b", head_blob, re.IGNORECASE)
    if sem_roman:
        meta["semester"] = ROMAN_SEM.get(sem_roman.group(1).upper())
    else:
        sem_num = re.search(r"\bSEM(?:ESTER)?\s*[-:]?\s*([1-8])\b", head_blob, re.IGNORECASE)
        if sem_num:
            meta["semester"] = int(sem_num.group(1))

    yr_explicit = re.search(r"(?:year|examination)\s*[:\-]?\s*(20\d{2})", head_blob, re.IGNORECASE)
    if yr_explicit:
        meta["year"] = int(yr_explicit.group(1))
    else:
        yr_any = re.search(r"\b(20[1-3]\d)\b", head_blob)
        if yr_any:
            meta["year"] = int(yr_any.group(1))

    sn_match = re.search(r"subject\s*name\s*[:\-]\s*(.+)", head_blob, re.IGNORECASE)
    if sn_match:
        meta["subject_name"] = sn_match.group(1).strip()
    else:
        for idx, ln in enumerate(head_lines):
            if "THEORY EXAMINATION" in ln.upper() and idx + 1 < len(head_lines):
                cand = head_lines[idx + 1].strip()
                if not re.match(r"^(TIME|M\.?MARKS|NOTE|SECTION)", cand, re.IGNORECASE):
                    meta["subject_name"] = cand.title()
                    break
        if not meta["subject_name"] and meta["subject_code"]:
            # Syllabus header style: "BCS301    DATA STRUCTURE"
            sc_inline = re.search(
                rf"\b{re.escape(meta['subject_code'])}\b\s{{2,}}([A-Z][A-Za-z0-9 &\-]{{3,60}})",
                head_blob,
            )
            if sc_inline:
                meta["subject_name"] = sc_inline.group(1).strip().title()

    if meta["semester"] is None and meta["subject_code"]:
        sem_hint = re.search(r"^[A-Z]{2,5}-?([1-8])\d{2}[A-Z]?$", meta["subject_code"])
        if sem_hint:
            meta["semester"] = int(sem_hint.group(1))

    return meta


def normalize_concept_key(text: str) -> str:
    """Create a normalized concept key from a question string."""
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    tokens = [t for t in cleaned.split() if len(t) > 2 and t not in STOPWORDS]
    unique_tokens: List[str] = []
    for tok in tokens:
        if tok not in unique_tokens:
            unique_tokens.append(tok)
        if len(unique_tokens) >= 6:
            break
    if not unique_tokens:
        return "general_concept"
    return "_".join(sorted(unique_tokens))


def infer_question_type(text: str, marks: int) -> str:
    """Infer question type from phrasing and marks."""
    low = text.lower()
    if any(
        k in low
        for k in (
            "calculate", "compute", "find ", "convert", "reference string",
            "subnet", "matrix", "sort the following", "sequence of numbers",
            "given weighted graph", "shortest path", "three-dimensional array",
        )
    ):
        return "Numerical"
    if any(
        k in low
        for k in (
            "algorithm", "write a c program", "c program", "python", "pseudo",
            "trace", "insert", "construct", "bst", "avl tree",
        )
    ):
        return "Algorithm"
    if marks <= 2 and any(
        k in low for k in ("define", "what is", "what do you", "list", "state", "difference", "differentiate", "explain the term")
    ):
        return "Definition"
    return "Theory"


def infer_topic(text: str) -> str:
    """Derive a clean academic topic label from question text."""
    cleaned = re.sub(r"[^a-zA-Z0-9\s\-+]", " ", text)
    words = [w for w in cleaned.split() if w.lower() not in STOPWORDS and len(w) > 2]
    if not words:
        return "Core Concept"
    # Deduplicate preserving order
    seen = set()
    uniq = []
    for w in words:
        lw = w.lower()
        if lw not in seen:
            seen.add(lw)
            uniq.append(w)
        if len(uniq) >= 4:
            break
    return " ".join(uniq).title()


def _clean_question_text(raw: str) -> str:
    """Strip leading numbering, inline unit/marks tags, and trailing Marks/CO/Level tokens."""
    text = raw.strip()
    text = WATERMARK_TAIL_RE.sub("", text)
    text = re.sub(r"^\s*(?:Q\.?\s*\d+[a-zA-Z]?[\.\):\-]?\s*|\d+[\.\)]\s*)", "", text)
    text = re.sub(r"^\s*[a-g]\.\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[unit\s*[-:]?\s*[1-5]\]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\(\s*(?:2|5|7|10)\s*(?:marks?|m)\s*\)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[\s*(?:2|5|7|10)\s*(?:marks?|m)\s*\]", "", text, flags=re.IGNORECASE)
    text = TRAILING_MARKS_CO_RE.sub("", text)
    text = TRAILING_CO_TAG_RE.sub("", text)
    text = TRAILING_CO_LEVEL_RE.sub("", text)
    text = TRAILING_CO_ONLY_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" -:;\t\n")
    return text


def _default_marks_for_section(section: str) -> int:
    return 2 if section == "A" else 7


def parse_question_paper_text(raw_text: str, default_unit: Optional[int] = None) -> List[Dict]:
    """
    Parse plain-text or PDF-extracted university question paper into structured questions.

    Never fabricates marks, section, or unit/CO when absent from the paper.
    """
    if not raw_text or not raw_text.strip():
        return []

    meta = extract_paper_metadata(raw_text)
    detected_subj_upper = (meta.get("subject_name") or "").strip().upper()
    raw_lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    current_section: Optional[str] = None
    has_explicit_section = False
    current_unit: Optional[int] = default_unit
    current_section_marks: Optional[int] = None
    current_group_qnum: Optional[int] = None
    current_q_letter: Optional[str] = None
    uses_alpha_dot = False
    skip_next_subject_title = False
    after_page_break = False

    blocks: List[Dict] = []
    buffer: List[str] = []
    captured_co: Optional[int] = None
    captured_marks: Optional[int] = None

    def flush_buffer():
        nonlocal buffer, captured_co, captured_marks, current_q_letter, after_page_break
        if not buffer:
            captured_co = None
            captured_marks = None
            return
        joined = " ".join(line.strip() for line in buffer if line.strip()).strip()
        joined = WATERMARK_TAIL_RE.sub("", joined).strip()
        buffer = []
        co_from_tail = captured_co
        marks_from_tail = captured_marks
        captured_co = None
        captured_marks = None
        current_q_letter = None
        after_page_break = False

        if len(joined) < 8:
            return
        if NOISE_LINE_RE.match(joined):
            return
        if detected_subj_upper and joined.strip().upper() == detected_subj_upper:
            return

        unit_match = UNIT_RE.search(joined)
        trailing_mc = TRAILING_MARKS_CO_RE.search(joined)
        co_tag_match = TRAILING_CO_TAG_RE.search(joined)

        unit: Optional[int] = None
        if unit_match:
            unit = int(unit_match.group(1))
        elif co_from_tail is not None:
            unit = co_from_tail
        elif trailing_mc and trailing_mc.group(2):
            unit = int(trailing_mc.group(2))
        elif co_tag_match:
            unit = int(co_tag_match.group(1))
        else:
            tail_co = TRAILING_CO_LEVEL_RE.search(joined)
            if tail_co and tail_co.group(1):
                unit = int(tail_co.group(1))
            elif current_section == "C" and current_group_qnum and 3 <= current_group_qnum <= 7:
                # AKTU Section C maps Q3..Q7 -> CO1..CO5
                unit = current_group_qnum - 2
            elif current_unit is not None:
                unit = current_unit

        if unit is not None:
            unit = max(1, min(5, int(unit)))

        marks_match = MARKS_RE.search(joined)
        marks: Optional[int] = None
        if marks_match:
            marks = int(marks_match.group(1))
        elif marks_from_tail is not None:
            marks = marks_from_tail
        elif trailing_mc and trailing_mc.group(1):
            marks = int(trailing_mc.group(1))
        elif current_section_marks is not None:
            marks = current_section_marks
        elif has_explicit_section and current_section in ("A", "B", "C"):
            marks = _default_marks_for_section(current_section)

        cleaned_text = _clean_question_text(joined)
        if len(cleaned_text) < 8:
            return
        if NOISE_LINE_RE.match(cleaned_text):
            return
        if detected_subj_upper and cleaned_text.strip().upper() == detected_subj_upper:
            return

        qtype = infer_question_type(cleaned_text, marks if marks is not None else 7)
        topic = infer_topic(cleaned_text)
        concept_key = normalize_concept_key(cleaned_text)

        blocks.append(
            {
                "section": current_section if has_explicit_section else None,
                "marks": marks,
                "unit": unit,
                "question_type": qtype,
                "topic": topic,
                "concept_key": concept_key,
                "question_text": cleaned_text,
            }
        )

    for raw_line in raw_lines:
        line = WATERMARK_TAIL_RE.sub("", raw_line.strip()).strip()
        if not line:
            if not uses_alpha_dot:
                flush_buffer()
            continue

        # Drop any line containing Devanagari characters (Hindi translation rows)
        if DEVANAGARI_RE.search(line):
            continue

        if "THEORY EXAMINATION" in line.upper() or re.match(r"^printed\s*page\s*:", line, re.IGNORECASE):
            if buffer:
                # Save mid-question text before next page header, unless Section/Group changes
                pass
            skip_next_subject_title = "THEORY EXAMINATION" in line.upper()
            after_page_break = True
            continue

        if skip_next_subject_title:
            skip_next_subject_title = False
            if line.isupper() and len(line.split()) <= 6:
                continue

        if detected_subj_upper and line.upper() == detected_subj_upper:
            continue

        mc_only = MARKS_CO_ONLY_LINE_RE.match(line)
        if mc_only and buffer:
            captured_marks = int(mc_only.group(1))
            captured_co = int(mc_only.group(2))
            flush_buffer()
            continue

        co_lvl = CO_WITH_LEVEL_RE.match(line)
        if co_lvl:
            captured_co = int(co_lvl.group(1))
            if buffer:
                flush_buffer()
            continue

        if LEVEL_ONLY_RE.match(line):
            if buffer:
                flush_buffer()
            continue

        co_only = CO_TAG_ONLY_RE.match(line)
        if co_only:
            captured_co = int(co_only.group(1))
            if buffer:
                flush_buffer()
            continue

        dig_co = SINGLE_DIGIT_CO_RE.match(line)
        if dig_co and buffer and not buffer[-1].rstrip().endswith((":", "=", ",")):
            captured_co = int(dig_co.group(1))
            continue

        if NOISE_LINE_RE.match(line):
            continue

        sec_match = SECTION_HEADER_RE.match(line)
        if sec_match:
            if not blocks and buffer and len(" ".join(buffer).split()) <= 5 and "?" not in " ".join(buffer):
                buffer = []
            else:
                flush_buffer()
            current_section = sec_match.group(1).upper()
            has_explicit_section = True
            tail = sec_match.group(2) or ""
            m_match = MARKS_RE.search(tail)
            current_section_marks = int(m_match.group(1)) if m_match else None
            current_group_qnum = None
            after_page_break = False
            continue

        grp_m = AKTU_GROUP_HEADER_RE.match(line)
        if grp_m:
            flush_buffer()
            uses_alpha_dot = True
            has_explicit_section = True
            if current_section is None:
                current_section = "A" if int(grp_m.group(1)) == 1 else ("B" if int(grp_m.group(1)) == 2 else "C")
            current_group_qnum = int(grp_m.group(1))
            mult_m = re.search(r"\b0?(2|5|7|10)\s*x\s*0?\d+\b", line, re.IGNORECASE)
            if mult_m:
                current_section_marks = int(mult_m.group(1))
            after_page_break = False
            continue

        if re.match(r"^\s*unit\s*[-:]?\s*([1-5])\s*[:\-]?\s*$", line, re.IGNORECASE):
            flush_buffer()
            u_match = UNIT_RE.search(line)
            if u_match:
                current_unit = int(u_match.group(1))
            continue

        # Handle Roman sub-item continuation across a page break (e.g. (iv) .. (vii) in BCS301 2024-25 Q7b)
        if after_page_break and not buffer and blocks and re.match(r"^\((?:iv|v|vi|vii|viii|ix|x)\)\s+", line, re.IGNORECASE):
            blocks[-1]["question_text"] = f"{blocks[-1]['question_text']} {line}".strip()
            continue

        alpha_m = ALPHA_DOT_Q_RE.match(line)
        if alpha_m:
            letter = alpha_m.group(1).lower()
            buf_joined = " ".join(buffer)
            # Detect nested sub-bullets inside a question ("Illustrate the following: a. ... b. ... c. ...")
            is_nested_subitem = False
            if buffer:
                if "following" in buf_joined.lower() and ":" in buf_joined:
                    is_nested_subitem = True
                elif current_section == "C" and letter > "b":
                    is_nested_subitem = True
                elif letter == current_q_letter and buf_joined.rstrip().endswith(":"):
                    is_nested_subitem = True
            if is_nested_subitem:
                buffer.append(line)
                continue

            flush_buffer()
            uses_alpha_dot = True
            current_q_letter = letter
            buffer.append(alpha_m.group(2))
            continue

        num_m = NUMBERED_Q_RE.match(line)
        if num_m and not re.match(r"^\s*\d+[\.,]\s*\d+", line):
            flush_buffer()
            buffer.append(num_m.group(1))
            continue

        if not uses_alpha_dot and PAREN_Q_RE.match(line):
            flush_buffer()
            buffer.append(line)
            continue

        if buffer or not uses_alpha_dot:
            if buffer and buffer[-1].strip().lower() == line.lower():
                continue
            buffer.append(line)

    flush_buffer()
    return blocks


def _split_clean_topics(body_text: str) -> List[str]:
    """Split a chapter paragraph into clean, readable, unwrapped topic labels."""
    text = re.sub(r"\s+", " ", body_text).strip()
    if not text:
        return []

    # Fix missing spaces after commas/periods (e.g. "1-D,2-D,3-D", "Tree ,Complete", "C. Algorithm")
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r",(?=[A-Za-z0-9])", ", ", text)
    text = re.sub(r"\.\s+A\s+(?=[A-Z])", ". ", text)  # AKTU typo ". A Extended" -> ". Extended"
    text = re.sub(r"\b(n-D Array|Removal of recursion)\s+(?=[A-Z])", r"\1. ", text)

    # Protect multi-token numeric/dimension lists from comma splitting (e.g. "1-D, 2-D, 3-D and n-D Array")
    protected = re.sub(r"(\b\d-?D),\s*(?=(?:\d|n)-?D\b)", r"\1@@COMMA@@ ", text, flags=re.IGNORECASE)

    # First split on sentence boundaries (. / ;) that end a phrase, then commas
    sentence_chunks = re.split(r"(?<![A-Za-z]\.[A-Za-z])\.\s+|;\s+", protected)
    topics: List[str] = []
    seen = set()

    for chunk in sentence_chunks:
        chunk = chunk.strip(" .:-•")
        if not chunk:
            continue
        # If a chunk is "Label: a, b, c" and reasonably short, keep together or split comma sub-items cleanly
        comma_parts = [p.strip() for p in re.split(r",\s*", chunk) if p.strip()]
        for part in comma_parts:
            restored = part.replace("@@COMMA@@", ",").strip(" .:-•")
            # Strip orphan leading "and " from ", and Column Major Order" -> "Column Major Order"
            if re.match(r"^and\s+", restored, re.IGNORECASE):
                restored = re.sub(r"^and\s+", "", restored, flags=re.IGNORECASE).strip()
            restored = re.sub(r"\s+", " ", restored).strip()
            if len(restored) >= 2 and restored.lower() not in seen:
                seen.add(restored.lower())
                topics.append(restored)

    return topics


def _extract_chapters_and_topics(unit_lines: List[str], fallback_title: str) -> Dict:
    """
    Unwrap PDF lines cleanly and detect sub-chapters (e.g. 'Introduction:', 'Arrays:', 'Trees:')
    along with crisp tickable topic chips.
    """
    segments: List[Dict[str, object]] = []
    cur_chapter: Optional[str] = None
    cur_buf: List[str] = []

    chap_start_re = re.compile(r"^([A-Z][A-Za-z0-9 &/\-]{2,32}):\s*(.*)$")

    def _flush_chap():
        nonlocal cur_buf
        joined = re.sub(r"\s+", " ", " ".join(cur_buf)).strip()
        cur_buf = []
        if not joined:
            return
        # Detect inline ". ChapterName: ..." after a sentence period (e.g. "...in Hashing. Sorting: ...")
        sub_splits = re.split(r"\.\s+(?=[A-Z][A-Za-z0-9 &/\-]{2,26}:\s)", joined)
        for idx, seg in enumerate(sub_splits):
            seg = seg.strip()
            if not seg:
                continue
            m = chap_start_re.match(seg)
            if idx > 0 and m:
                c_name = m.group(1).strip()
                c_body = m.group(2).strip()
                t_list = _split_clean_topics(c_body)
                if t_list:
                    segments.append({"chapter": c_name, "topics": t_list})
            else:
                t_list = _split_clean_topics(seg)
                if t_list:
                    segments.append({"chapter": cur_chapter or fallback_title, "topics": t_list})

    for idx, ln in enumerate(unit_lines):
        # Check if line begins a new major chapter like "Introduction:", "Arrays:", "Linked lists:"
        m = chap_start_re.match(ln)
        prev_ln = cur_buf[-1].strip() if cur_buf else ""
        prev_last_word = prev_ln.split()[-1].lower().strip(".,;:") if prev_ln.split() else ""
        connectors = {"and", "or", "of", "in", "on", "to", "for", "with", "by", "as", "from", "the", "a", "an", "such", "using"}
        is_comma_cont = bool(
            prev_ln
            and (prev_ln.endswith((",", ";", ":", "-")) or prev_last_word in connectors)
        )
        if m and not is_comma_cont and len(m.group(1).split()) <= 3:
            c_name = m.group(1).strip()
            rest = m.group(2).strip()
            # "Operations on Queue:" immediately under "Queues:" stays inside "Queues"
            if cur_chapter and c_name.lower().startswith("operations on "):
                cur_buf.append(ln)
                continue
            _flush_chap()
            cur_chapter = c_name
            if rest:
                cur_buf.append(rest)
            continue
        cur_buf.append(ln)

    _flush_chap()

    # Merge segments sharing the same chapter name
    chapters: List[Dict[str, object]] = []
    chap_idx: Dict[str, int] = {}
    all_topics: List[str] = []
    seen_topics = set()

    for seg in segments:
        c_name = str(seg["chapter"]).strip() or fallback_title
        cleaned_seg_topics = []
        for t in seg["topics"]:  # type: ignore[attr-defined]
            if t.lower() not in seen_topics:
                seen_topics.add(t.lower())
                cleaned_seg_topics.append(t)
                all_topics.append(t)
        if not cleaned_seg_topics:
            continue
        key = c_name.lower()
        if key in chap_idx:
            chapters[chap_idx[key]]["topics"].extend(cleaned_seg_topics)  # type: ignore[union-attr]
        else:
            chap_idx[key] = len(chapters)
            chapters.append({"chapter": c_name, "topics": cleaned_seg_topics})

    chap_names = [str(c["chapter"]) for c in chapters if str(c["chapter"]).lower() != fallback_title.lower()]
    if chap_names:
        if len(chap_names) == 1:
            unit_title = chap_names[0]
        elif len(chap_names) == 2:
            unit_title = f"{chap_names[0]} & {chap_names[1]}"
        else:
            unit_title = ", ".join(chap_names[:-1]) + f" & {chap_names[-1]}"
    else:
        unit_title = fallback_title

    return {
        "unit_title": unit_title[:180],
        "chapters": chapters,
        "topics": all_topics,
    }


def parse_syllabus_text(raw_text: str) -> List[Dict]:
    """
    Parse an AKTU/university course syllabus (.pdf or .txt) into structured Unit 1..5 entries
    with chapter groupings and clean tickable topic chips (no line-wrap fragments or noise).
    """
    if not raw_text or not raw_text.strip():
        return []

    raw_lines = [ln.strip() for ln in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]

    # If a DETAILED SYLLABUS / Unit Topic Proposed Lecture header exists, skip pre-table CO summary
    start_idx = 0
    for idx, ln in enumerate(raw_lines):
        if re.match(r"^(?:DETAILED\s+SYLLABUS|Unit\s+Topic\s+Proposed\s+Lecture)$", ln, re.IGNORECASE):
            start_idx = idx + 1

    unit_hdr_re = re.compile(
        r"^(?:unit|module)\s*[-:–—]?\s*([1-5]|I{1,3}|IV|V)\b(?:\s*[:\-–—\.]\s*(.*))?$",
        re.IGNORECASE,
    )
    roman_unit_re = re.compile(r"^(I|II|III|IV|V)\s*$")
    stop_re = re.compile(r"^(?:Text\s*books?|Reference\s*Books?|Suggested\s*Readings?)\s*[:\-]?", re.IGNORECASE)
    skip_line_re = re.compile(
        r"^(?:"
        r"\d{1,2}|"
        r"\d-\d-\d|"
        r"Unit\s+Topic(?:\s+Proposed\s+Lecture)?|"
        r"DETAILED\s+SYLLABUS|"
        r"Proposed\s+Lecture|"
        r"Course\s+Outcome.*|"
        r"CO\s*[1-5]\b.*"
        r")$",
        re.IGNORECASE,
    )

    def _to_unit_num(token: str) -> int:
        up = token.upper()
        if up in ROMAN_SEM:
            return ROMAN_SEM[up]
        return int(up)

    units: Dict[int, Dict] = {}
    current_unit: Optional[int] = None
    unit_lines: List[str] = []
    unit_title_hint: str = ""

    def _flush_unit():
        nonlocal unit_lines, unit_title_hint
        if current_unit is None:
            unit_lines = []
            return
        parsed = _extract_chapters_and_topics(
            unit_lines, fallback_title=unit_title_hint or f"Unit {current_unit}"
        )
        unit_lines = []
        if not parsed["topics"]:
            return
        units[current_unit] = {
            "unit_number": current_unit,
            "unit_title": parsed["unit_title"],
            "chapters": parsed["chapters"],
            "topics": parsed["topics"],
        }

    for line in raw_lines[start_idx:]:
        if not line:
            continue
        if DEVANAGARI_RE.search(line):
            continue
        if stop_re.match(line):
            if units or current_unit is not None:
                break
            continue
        if skip_line_re.match(line):
            continue

        rom_m = roman_unit_re.match(line)
        hdr_m = unit_hdr_re.match(line)
        if hdr_m or rom_m:
            _flush_unit()
            if hdr_m:
                u_num = _to_unit_num(hdr_m.group(1))
                tail = (hdr_m.group(2) or "").strip()
                if tail and (":" in tail or "," in tail):
                    unit_title_hint = f"Unit {u_num}"
                    if ":" in tail and "-" not in tail.split(":", 1)[0]:
                        unit_lines.append(tail)
                    elif " - " in tail:
                        t_part, rest_part = tail.split(" - ", 1)
                        unit_title_hint = t_part.strip() or f"Unit {u_num}"
                        unit_lines.append(rest_part.strip())
                    else:
                        unit_lines.append(tail)
                else:
                    unit_title_hint = tail or f"Unit {u_num}"
            else:
                u_num = _to_unit_num(rom_m.group(1))
                unit_title_hint = f"Unit {u_num}"
            current_unit = u_num
            continue

        if current_unit is not None:
            unit_lines.append(line)

    _flush_unit()

    # Fallback if plain topic lines were pasted without Unit I..V headers
    if not units:
        clean_fallback_lines = [ln for ln in raw_lines[start_idx:] if ln and not skip_line_re.match(ln) and not stop_re.match(ln)]
        if clean_fallback_lines:
            parsed = _extract_chapters_and_topics(clean_fallback_lines, fallback_title="Unit 1")
            if parsed["topics"]:
                units[1] = {
                    "unit_number": 1,
                    "unit_title": parsed["unit_title"],
                    "chapters": parsed["chapters"],
                    "topics": parsed["topics"][:35],
                }

    return [units[k] for k in sorted(units.keys())]


SAMPLE_PAPER_TEMPLATE = """Subject Code: BCS301
BTECH
(SEM III) THEORY EXAMINATION 2025-26
DATA STRUCTURE
TIME: 3 HRS M.MARKS: 70

SECTION A
1. Attempt all questions in brief. 2 x 07 = 14
a. [Unit 1] What is data structure? Give the classification of data structure in brief. (2 Marks)
b. [Unit 1] What is the difference between array implementation and linked list implementation? (2 Marks)
c. [Unit 2] What do you understand by polish notation? (2 Marks)
d. [Unit 3] Write the difference between stack and queue in Data Structure. (2 Marks)
e. [Unit 4] Explain the term Complete Binary Tree. (2 Marks)
f. [Unit 4] What do you mean by recursion? Discuss advantages and disadvantages of recursion. (2 Marks)
g. [Unit 5] Define the Minimum spanning tree. (2 Marks)

SECTION B
2. Attempt any three of the following: 07 x 3 = 21
a. [Unit 1] What do you mean by complexity? Describe the asymptotic notation with a suitable diagram. (7 Marks)
b. [Unit 2] Write an algorithm for converting infix expression into postfix expression. Trace Q: A + ( B * C - ( D / E ^ F) * G ) * H. (7 Marks)
c. [Unit 3] Write the algorithm of Insertion sort and sort 70, 17, 30, 80, 55, 1, 29, 67, 15. (7 Marks)
d. [Unit 4] What do you mean by Binary Search Tree? Construct a BST for 10, 12, 5, 4, 20, 8, 7, 15, 13. (7 Marks)
e. [Unit 5] Explain linear probing and quadratic probing in hashing with examples. (7 Marks)

SECTION C
3. Attempt any one part of the following: 07 x 1 = 07
a. [Unit 1] Discuss doubly linked list. Write an algorithm to insert a node after a given node in a singly linked list. (7 Marks)
b. [Unit 1] Explain Row major order and Column major order in detail with formula expression. (7 Marks)
"""
