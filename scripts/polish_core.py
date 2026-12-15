#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""polish_core.py — deterministic academic-polish scaffolding with evidence.

Part of the `scipdf-polish` skill (Writing 02 / Academic Language Editing).
Python stdlib only (+ optional scipdf_core for PDF layout parsing).
No network, no model calls. The LLM agent does the actual polishing;
this core guarantees the four challenge properties mechanically:

  改得对  sentence-level edit log with controlled edit types + reasons
  说得像  glossary-driven whole-text terminology consistency rescan
  没改坏  protected tokens / numbers / negation / hedge-strength / causal /
          concessive preservation checks (no silent strengthening/weakening)
  讲得清  every change carries original/revised/type/reason + anchors;
          minimal-edit metrics (changed-sentence ratio, char edit distance)

Subcommands:
  prepare   material -> sentences.json / glossary.json / polish_plan.md
  verify    sentences + edits (+ polished.md) -> verify_report.json
  selftest  synthetic assertions (good pass + defect detection)
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict

SCHEMA = "scipdf-polish/v1"
TOOL_VERSION = "1.0.0"

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- utilities

def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def norm_ws(s):
    return re.sub(r"\s+", " ", s).strip()


def is_cjk(ch):
    return "\u4e00" <= ch <= "\u9fff"


def cjk_ratio(s):
    return sum(1 for c in s if is_cjk(ch := c)) / len(s) if s else 0.0


# ---------------------------------------------------------------- protection
# Same protected-token discipline as scipdf-translate: numbers/units,
# citations, figure refs, inline equations must survive polishing verbatim.

CITATION_RE = re.compile(r"\[(\d+(?:\s*[,，;–-]\s*\d+)*)\]|\((?:[A-Z][A-Za-z'’-]+(?:\s+(?:et\s+al\.?|&|and)\s+[A-Z][A-Za-z'’-]+)?,\s*(?:19|20)\d{2}[a-z]?)\)")
NUM_UNIT_RE = re.compile(
    r"(?<![\w.])(\d+(?:[.,]\d+)*(?:\s*[×xX*]\s*10\s*[\^]?\s*[-+]?\d+)?)\s*"
    r"(%|°C|°F|K|km|cm|mm|µm|μm|nm|pm|mg|kg|g|µg|μg|ng|mL|ml|L|l|mol|mM|μM|µM|nM|pM|"
    r"M|Hz|kHz|MHz|GHz|THz|eV|keV|MeV|GeV|Pa|kPa|MPa|GPa|bar|mbar|atm|Torr|"
    r"s|ms|µs|μs|ns|ps|fs|min|h|hr|hours?|days?|weeks?|months?|years?|"
    r"W|kW|MW|GW|J|kJ|MJ|cal|kcal|V|mV|kV|A|mA|µA|μA|Ω|ohm|"
    r"m|cm|inch|in|ft|dpi|ppi|px|GB|MB|KB|TB|Gbps|Mbps|rpm|fps|"
    r"ppm|ppb|wt%|vol%|at%|dB|lm|lx|cd|N|kN|Da|kDa|bp|kb|kbp|aa|残基)?",
)
EQ_INLINE_RE = re.compile(r"\$[^$]+\$|\\\([^)]*\\\)|\\\[[^\]]*\\\]")
FIGREF_RE = re.compile(r"\b(?:Fig(?:ure)?s?\.?|Table|Tab\.?|Eq(?:uation)?\.?|Scheme|Algorithm|图|表|式|公式)\s*\(?\d+[A-Za-z]?(?:\s*[,，和与and&-]\s*\(?\d+[A-Za-z]?)*\)?", re.I)
NEGATION_RE = re.compile(r"\b(not|no|never|neither|nor|without|cannot|can't|couldn't|didn't|doesn't|don't|isn't|aren't|wasn't|weren't|hasn't|haven't|failed to|absence of|lack of|unlikely|rarely|hardly|scarcely)\b|不|没有|未|无法|缺乏|并非|绝不", re.I)
CAUSAL_RE = re.compile(r"\b(because|since|therefore|thus|hence|consequently|as a result|due to|leads? to|lead to|led to|results? in|resulted in|caus(?:e|es|ed|ing)|attribut(?:e|es|ed) to|so that|thereby)\b|因为|由于|因此|所以|因而|故|导致|致使|从而|使得", re.I)
CONCESSIVE_RE = re.compile(r"\b(although|though|even though|however|nevertheless|nonetheless|despite|in spite of|whereas|while|yet|but|albeit)\b|虽然|尽管|然而|但是|不过|即使|即便|尽管如此", re.I)


def protect(text):
    """Return protected token list with spans; placeholders are stable ids."""
    tokens = []
    spans = []

    def add(kind, m):
        tid = "P%03d" % (len(tokens) + 1)
        tokens.append({"id": tid, "kind": kind, "text": m.group(0),
                       "start": m.start(), "end": m.end()})
        spans.append((m.start(), m.end()))

    for m in EQ_INLINE_RE.finditer(text):
        add("equation", m)
    covered = lambda s, e: any(s < ce and e > cs for cs, ce in spans)
    for m in CITATION_RE.finditer(text):
        if not covered(m.start(), m.end()):
            add("citation", m)
    for m in FIGREF_RE.finditer(text):
        if not covered(m.start(), m.end()):
            add("figure_ref", m)
    for m in NUM_UNIT_RE.finditer(text):
        if not covered(m.start(), m.end()) and m.group(0).strip():
            add("number_unit", m)
    tokens.sort(key=lambda t: t["start"])
    for i, t in enumerate(tokens):
        t["id"] = "P%03d" % (i + 1)
    return tokens


def mask(text, tokens):
    out = text
    for t in sorted(tokens, key=lambda t: -t["start"]):
        out = out[:t["start"]] + "⟨%s⟩" % t["id"] + out[t["end"]:]
    return out


def unmask(text, tokens):
    for t in tokens:
        text = text.replace("⟨%s⟩" % t["id"], t["text"])
    return text


# ---------------------------------------------------------------- hedge strength
# Ladder: 3 = certain/strong, 2 = likely/probable, 1 = tentative, 0 = none.
# Dropping a hedge or replacing may->must is a strength change (没改坏).

HEDGE_LEVELS = [
    (3, re.compile(r"\b(must|will|certainly|definitely|undoubtedly|always|prove(?:s|n)?|demonstrat(?:e|es|ed)|confirm(?:s|ed)?|clearly|inevitably)\b|必然|肯定|必定|无疑|总是|证明|确证|清楚地", re.I)),
    (2, re.compile(r"\b(probably|likely|probable|expected to|in all likelihood)\b|很可能|大概率|预计", re.I)),
    (1, re.compile(r"\b(may|might|could|possibly|suggest(?:s|ed|ing)?|indicat(?:e|es|ed|ing)|appear(?:s|ed)?|seem(?:s|ed)?|estimate(?:d|s)?|approximately|about|roughly|around|up to|at least|at most|tend(?:s|ed)?|potential(?:ly)?|presumabl(?:y|e)|somewhat|relatively|partially|in some cases|under certain conditions)\b|可能|或许|大概|大约|似乎|表明|提示|显示|意味着|倾向于|潜在|部分|相对|约|左右|至少|至多|不超过", re.I)),
]


def hedge_strength(text):
    """Return (max_level, matched markers). Level 0 = no hedge/strong claim."""
    found = []
    for level, rx in HEDGE_LEVELS:
        for m in rx.finditer(text):
            found.append({"level": level, "marker": m.group(0)})
    return (max((f["level"] for f in found), default=0), found)


# ---------------------------------------------------------------- terminology

STOPWORDS = set("""a an the and or but if then else when while of in on at by for with without within
from to into onto over under above below between among during before after since until unless
this that these those it its they them their we our you your i he she his her as is are was were
be been being am do does did done have has had having will would shall should can could may might
must not no nor so than too very also both each either neither all any some many much few several
such only own same other another more most less least further once here there where which who whom
whose what how why whether via per et al etc eg ie vs versus using used use uses based results result
show shows showed shown study studies paper article method methods approach approachs proposed present
proposes new novel recent recently however therefore thus hence moreover furthermore although though
""".split())

TERM_CAND_RE = re.compile(r"\b([A-Z][A-Za-z0-9]+(?:[- ][A-Za-z0-9]+){0,4})\b")
ACRONYM_RE = re.compile(r"\(([A-Z][A-Z0-9]{1,9})\)")
ACRO_DEF_RE = re.compile(r"\b([a-z][a-z0-9]+(?:[- ][a-z0-9]+){0,5})\s*\(([A-Z][A-Z0-9]{1,9})\)")


def extract_terms(text, top_k=40):
    """Deterministic term candidates: acronym definitions, capitalized phrases,
    frequent domain bigrams. Agent confirms canonical forms before polishing."""
    terms = {}
    for m in ACRO_DEF_RE.finditer(text):
        full, acro = norm_ws(m.group(1)), m.group(2)
        terms.setdefault(acro, {"term": acro, "full_form": full,
                                "count": 0, "kind": "acronym", "canonical": None,
                                "first_occurrence_span": [m.start(), m.end()]})
    for m in ACRONYM_RE.finditer(text):
        a = m.group(1)
        if a in terms:
            terms[a]["count"] += 1
        elif len(a) >= 2 and a not in ("PDF", "URL", "DOI", "HTML", "XML", "JSON", "API", "CPU", "GPU"):
            terms.setdefault(a, {"term": a, "full_form": None, "count": 1,
                                 "kind": "acronym", "canonical": None})
    cap_counter = Counter()
    for m in TERM_CAND_RE.finditer(text):
        phrase = norm_ws(m.group(1))
        words = phrase.split()
        if len(phrase) < 4 or all(w.lower() in STOPWORDS for w in words):
            continue
        if words[0].lower() in STOPWORDS and len(words) == 1:
            continue
        cap_counter[phrase] += 1
    for phrase, cnt in cap_counter.most_common(top_k):
        if cnt >= 2 and phrase not in terms:
            terms[phrase] = {"term": phrase, "full_form": None, "count": cnt,
                             "kind": "proper_or_domain", "canonical": None}
    low = text.lower()
    bi_counter = Counter()
    words = re.findall(r"[a-z][a-z0-9-]{2,}", low)
    for a, b in zip(words, words[1:]):
        if a in STOPWORDS or b in STOPWORDS:
            continue
        bi_counter[a + " " + b] += 1
    for bi, cnt in bi_counter.most_common(top_k):
        if cnt >= 3 and bi not in terms:
            terms[bi] = {"term": bi, "full_form": None, "count": cnt,
                         "kind": "domain_bigram", "canonical": None}
    out = sorted(terms.values(), key=lambda t: (-t["count"], t["term"]))[:top_k]
    return out


def detect_term_variants(text):
    """Deterministic drift candidates: case/hyphen/space variants of the same
    lowercase token sequence, and acronym case variants. Agent decides canonical."""
    groups = defaultdict(Counter)
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9]*(?:[- ][A-Za-z0-9]+){0,3}", text, re.I):
        surface = m.group(0)
        if surface.isupper():
            continue  # acronyms handled by the case-variant pass below
        words = surface.split()
        while words and words[0].lower() in STOPWORDS:
            words.pop(0)
        while words and words[-1].lower() in STOPWORDS:
            words.pop()
        if len(words) < 2:
            continue  # multi-word concepts only; single words are too noisy
        surface = " ".join(words)
        key = re.sub(r"[-\s]+", " ", surface).lower()
        if len(key) < 4:
            continue
        groups[key][surface] += 1
    variants = []
    for key, surfaces in groups.items():
        if len(surfaces) > 1:
            variants.append({"concept_key": key,
                             "surfaces": dict(surfaces),
                             "kind": "case_hyphen_space"})
    acro_groups = defaultdict(Counter)
    for m in re.finditer(r"\b[A-Z][A-Za-z0-9]{1,9}\b", text):
        s = m.group(0)
        if s.isupper() or (len(s) >= 3 and sum(c.isupper() for c in s) >= 2):
            acro_groups[s.upper()][s] += 1
    for key, surfaces in acro_groups.items():
        if len(surfaces) > 1 and key not in {v["concept_key"].upper() for v in variants}:
            variants.append({"concept_key": key, "surfaces": dict(surfaces),
                             "kind": "acronym_case"})
    return variants


def check_term_consistency(sentences, revisions, glossary):
    """For each locked term (canonical set), flag sentences where the source
    concept appears but the canonical form is missing from the revision."""
    issues = []
    usage = defaultdict(lambda: defaultdict(list))
    locked = {g["term"]: g for g in glossary if g.get("canonical")}
    for sent, rev in zip(sentences, revisions):
        text = rev.get("revised") or ""
        sid = sent["sent_id"]
        src = sent.get("source_text") or ""
        for term, g in locked.items():
            if term.lower() in src.lower():
                expected = g["canonical"]
                if expected in text:
                    usage[term][expected].append(sid)
                else:
                    alts = [g2["canonical"] for t2, g2 in locked.items()
                            if t2 != term and g2["canonical"] and g2["canonical"] in text]
                    usage[term]["(missing:" + expected + ")"].append(sid)
                    issues.append({"type": "term_missing_or_variant", "term": term,
                                   "expected": expected, "sent_id": sid,
                                   "possible_variants": alts})
    consistency = {}
    for term, variants in usage.items():
        consistency[term] = {"variants": {v: sids for v, sids in variants.items()},
                             "consistent": len(variants) == 1 and
                             not any(v.startswith("(missing") for v in variants)}
    return consistency, issues


# ---------------------------------------------------------------- segmentation

ABBREV_GUARD = re.compile(
    r"\b(?:et al|e\.g|i\.e|vs|Fig|Figs|Eq|Eqs|Tab|Dr|Prof|Mr|Mrs|Ms|St|approx|cf|Ref|Refs|No|Vol|pp)\.$", re.I)


def split_sentences(text, base_span=0):
    """Sentence split with char spans. EN: .!? followed by space+capital/digit
    (abbreviation-guarded). ZH: 。！？；. Returns [(sentence, start, end)]."""
    out = []
    n = len(text)
    start = 0
    i = 0
    while i < n:
        ch = text[i]
        boundary = False
        if ch in "。！？；":
            boundary = True
        elif ch in ".!?":
            # abbreviation guard: look back at the token ending with this dot
            if ch == ".":
                head = text[start:i + 1]
                if ABBREV_GUARD.search(head):
                    i += 1
                    continue
                # decimal / version numbers: dot between digits is not a boundary
                if i > 0 and i + 1 < n and text[i - 1].isdigit() and text[i + 1].isdigit():
                    i += 1
                    continue
            j = i + 1
            while j < n and text[j] in "\"')」』”’":
                j += 1
            if j >= n:
                boundary = True
            elif text[j] in " \t\n":
                k = j
                while k < n and text[k] in " \t\n":
                    k += 1
                if k >= n or text[k].isupper() or text[k].isdigit() or is_cjk(text[k]) or text[k] in "([{\"“‘":
                    boundary = True
                    i = k - 1  # consume trailing whitespace into this sentence
            elif is_cjk(text[j]) if j < n else False:
                boundary = True
        if boundary:
            seg = text[start:i + 1]
            if seg.strip():
                out.append((seg.strip(), base_span + start, base_span + i + 1))
            start = i + 1
        i += 1
    if start < n and text[start:].strip():
        out.append((text[start:].strip(), base_span + start, base_span + n))
    return out


def sentences_from_text(text, origin="material.txt"):
    """Paragraph split (blank lines) then sentence split; stable sent ids."""
    sents = []
    pos = 0
    para_no = 0
    for chunk in re.split(r"\n\s*\n", text):
        start = text.find(chunk, pos)
        if start < 0:
            start = pos
        pos = start + len(chunk)
        if not chunk.strip():
            continue
        para_no += 1
        for sent, s, e in split_sentences(chunk, base_span=start):
            t = norm_ws(sent)
            if not t:
                continue
            sents.append({
                "sent_id": "T%04d" % (len(sents) + 1),
                "para_no": para_no, "kind": "sentence",
                "page": None, "bbox": None,
                "char_span": [s, e], "origin": origin,
                "source_text": t,
                "source_lang": "zh" if cjk_ratio(t) > 0.3 else "en",
                "protected": protect(t),
            })
    return sents


def sentences_from_parsed(parsed):
    """PDF blocks -> sentences with page/bbox anchors from the block."""
    sents = []
    for b in parsed.get("blocks", []):
        if b["kind"] not in ("paragraph", "heading", "caption"):
            continue
        text = norm_ws(b["text"])
        if not text:
            continue
        parts = split_sentences(text) or [(text, 0, len(text))]
        for sent, s, e in parts:
            t = norm_ws(sent)
            if not t:
                continue
            sents.append({
                "sent_id": "T%04d" % (len(sents) + 1),
                "para_no": None, "kind": b["kind"],
                "block_id": b["id"], "page": b["page"], "bbox": b["bbox"],
                "section_id": b.get("section_id"),
                "char_span": [s, e],
                "source_text": t,
                "source_lang": "zh" if cjk_ratio(t) > 0.3 else "en",
                "protected": protect(t),
            })
    return sents


# ---------------------------------------------------------------- edit log

EDIT_TYPES = ["grammar", "syntax", "collocation", "punctuation", "terminology",
              "tone", "register", "semantic_preservation", "zh_en_idiom",
              "restructure", "other"]


def levenshtein(a, b, cap=4000):
    """Char edit distance; inputs longer than cap are truncated (noted)."""
    truncated = len(a) > cap or len(b) > cap
    a, b = a[:cap], b[:cap]
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1], truncated


def build_plan(sentences, glossary, variants, style=None):
    lines = ["# Polish plan (generated by polish_core prepare)",
             "",
             "Style/venue: %s" % (style or "(agent reads task.md: journal/thesis/grant/review-reply)"),
             "Sentences: %d | glossary entries: %d | variant candidates: %d" % (
                 len(sentences), len(glossary), len(variants)),
             "",
             "Rules for the polishing agent:",
             "1. Polish EVERY sentence in order; keep sent_id unchanged.",
             "2. Minimal edit: fix real errors (grammar/syntax/collocation/punctuation),",
             "   unify terminology to the locked glossary, adjust tone/register to the",
             "   target venue. Do NOT rewrite wholesale or paraphrase for its own sake.",
             "3. Keep every ⟨Pxxx⟩ placeholder verbatim (numbers/units/citations/",
             "   equations/figure refs); they are restored and checked by verify.",
             "4. Preserve meaning: negation scope, hedge strength (may!=must),",
             "   causal vs correlational claims, conditions and quantifiers.",
             "5. Log EVERY change in edits.json: {sent_id, original, revised,",
             "   edit_type (controlled vocabulary), reason}. Unchanged sentences",
             "   need no entry. No silent bulk rewrites.",
             "6. Write the full polished text to polished.md (same paragraph order).",
             "7. If a sentence cannot be polished faithfully, keep it unchanged and",
             "   record status=needs_human with a reason; never guess facts.",
             "",
             "## Glossary (agent sets canonical forms, then locks)",
             "| term | kind | count | full_form | canonical |",
             "|---|---|---|---|---|"]
    for g in glossary:
        lines.append("| %s | %s | %d | %s | %s |" % (
            g["term"], g["kind"], g["count"], g.get("full_form") or "-",
            g.get("canonical") or "(agent fills)"))
    if variants:
        lines += ["", "## Variant candidates (drift to resolve)", ""]
        for v in variants:
            lines.append("- %s [%s]: %s" % (
                v["concept_key"], v["kind"],
                ", ".join("%s×%d" % (s, c) for s, c in v["surfaces"].items())))
    lines += ["", "## Sentences", ""]
    for s in sentences:
        anchor = ("page %s bbox %s" % (s["page"], s["bbox"])) if s.get("page") else \
                 ("char span %s in %s" % (s.get("char_span"), s.get("origin")))
        lines.append("### %s [%s] (%s)" % (s["sent_id"], s["kind"], anchor))
        lines.append("SOURCE: " + s["source_text"])
        lines.append("MASKED: " + mask(s["source_text"], s["protected"]))
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- verification

def verify(sentences, edits, glossary, polished_text=None, over_edit_threshold=0.6):
    """edits: list of {sent_id, original, revised, edit_type, reason, status?}.

    Checks per changed sentence: protected tokens, digit multiset, negation /
    causal / concessive parity, hedge-strength change, edit log completeness,
    edit_type vocabulary, original fidelity. Whole text: terminology rescan,
    coverage, minimal-edit metrics, polished.md consistency.
    """
    report = {"schema": SCHEMA, "tool_version": TOOL_VERSION,
              "sentences": [], "coverage": {}, "term_consistency": {},
              "minimal_edit": {}, "issues": [], "summary": {}}
    ed_by_id = defaultdict(list)
    for e in edits:
        ed_by_id[e.get("sent_id")].append(e)
    seg_ids = {s["sent_id"] for s in sentences}
    extra = sorted({e.get("sent_id") for e in edits} - seg_ids)
    for sid in extra:
        report["issues"].append({"type": "edit_unknown_sent_id", "sent_id": sid})

    revisions, changed, dist_total, dist_trunc = [], 0, 0, False
    src_chars = 0
    missing = []
    for s in sentences:
        sid = s["sent_id"]
        src = s["source_text"]
        src_chars += len(src)
        es = ed_by_id.get(sid, [])
        issues = []
        if not es:
            revisions.append({"sent_id": sid, "revised": src})
            report["sentences"].append({"sent_id": sid, "page": s.get("page"),
                                        "bbox": s.get("bbox"), "char_span": s.get("char_span"),
                                        "status": "unchanged", "issues": []})
            continue
        e = es[-1]
        if len(es) > 1:
            issues.append({"type": "duplicate_edit_entries", "count": len(es)})
        rev = e.get("revised")
        if rev is None:
            missing.append(sid)
            revisions.append({"sent_id": sid, "revised": src})
            report["sentences"].append({"sent_id": sid, "status": "missing_revision",
                                        "issues": [{"type": "edit_revision_missing"}]})
            report["issues"].append({"type": "edit_revision_missing", "sent_id": sid})
            continue
        revisions.append({"sent_id": sid, "revised": rev})
        if norm_ws(rev) == norm_ws(src):
            report["sentences"].append({"sent_id": sid, "status": "unchanged", "issues": []})
            continue
        changed += 1
        # log completeness (讲得清)
        if not e.get("edit_type"):
            issues.append({"type": "edit_type_missing"})
        elif e["edit_type"] not in EDIT_TYPES:
            issues.append({"type": "edit_type_not_in_vocabulary", "value": e["edit_type"]})
        if not norm_ws(e.get("reason") or ""):
            issues.append({"type": "edit_reason_missing"})
        if e.get("original") is not None and norm_ws(e["original"]) != norm_ws(src):
            issues.append({"type": "edit_original_mismatch"})
        if e.get("status") == "needs_human":
            issues.append({"type": "declared_needs_human", "reason": e.get("reason")})
        # protected tokens must survive verbatim (or as placeholders)
        rev_n = norm_ws(rev)
        for p in s["protected"]:
            if norm_ws(p["text"]) not in rev_n and "⟨%s⟩" % p["id"] not in rev:
                issues.append({"type": "protected_token_lost", "token_id": p["id"],
                               "kind": p["kind"], "expected": p["text"]})
        # digit multiset parity
        ds = Counter(re.findall(r"\d+(?:\.\d+)?", src))
        dd = Counter(re.findall(r"\d+(?:\.\d+)?", rev))
        if ds != dd:
            issues.append({"type": "number_mismatch",
                           "lost": dict(ds - dd), "added": dict(dd - ds)})
        # negation / causal / concessive presence parity
        for name, rx in (("negation", NEGATION_RE), ("causal", CAUSAL_RE),
                         ("concessive", CONCESSIVE_RE)):
            ns, nd = len(rx.findall(src)), len(rx.findall(rev))
            if ns > 0 and nd == 0:
                issues.append({"type": name + "_dropped",
                               "source_count": ns, "target_count": nd})
            elif ns == 0 and nd > 0 and name == "negation":
                issues.append({"type": name + "_added",
                               "source_count": ns, "target_count": nd})
        # hedge strength: no silent strengthening/weakening
        hs, hsrc = hedge_strength(src)
        hd, hdst = hedge_strength(rev)
        if hs != hd:
            issues.append({"type": "hedge_strength_changed",
                           "source_level": hs, "revised_level": hd,
                           "source_markers": [m["marker"] for m in hsrc],
                           "revised_markers": [m["marker"] for m in hdst]})
        elif hs > 0 and hd > 0 and {m["marker"].lower() for m in hsrc} != {m["marker"].lower() for m in hdst}:
            issues.append({"type": "hedge_marker_replaced",
                           "source_markers": [m["marker"] for m in hsrc],
                           "revised_markers": [m["marker"] for m in hdst],
                           "note": "same strength level; confirm meaning preserved"})
        # minimal-edit distance for this sentence
        d, trunc = levenshtein(norm_ws(src), rev_n)
        dist_total += d
        dist_trunc = dist_trunc or trunc
        ratio = d / max(len(norm_ws(src)), 1)
        if ratio > over_edit_threshold:
            issues.append({"type": "over_editing_sentence", "edit_ratio": round(ratio, 3),
                           "note": "near-rewrite; confirm necessity or split into logged minimal edits"})
        report["sentences"].append({
            "sent_id": sid, "page": s.get("page"), "bbox": s.get("bbox"),
            "char_span": s.get("char_span"),
            "status": e.get("status") or ("ok" if not issues else "needs_review"),
            "edit_type": e.get("edit_type"), "edit_ratio": round(ratio, 3),
            "issues": issues,
            "source_sha256": sha256_text(src), "revised_sha256": sha256_text(rev),
        })
        report["issues"].extend(dict(i, sent_id=sid) for i in issues)

    cons, term_issues = check_term_consistency(sentences, revisions, glossary)
    report["term_consistency"] = cons
    report["issues"].extend(term_issues)

    # polished.md consistency: every revised sentence must appear in the full text
    if polished_text is not None:
        pt_n = norm_ws(polished_text)
        lost = []
        for s, r in zip(sentences, revisions):
            if norm_ws(r["revised"]) not in pt_n:
                lost.append(s["sent_id"])
        if lost:
            report["issues"].append({"type": "polished_text_sentence_missing",
                                     "sent_ids": lost})
        report["polished_text"] = {"provided": True, "missing_sent_ids": lost,
                                   "sha256": sha256_text(polished_text)}
    else:
        report["polished_text"] = {"provided": False}

    n = len(sentences)
    ok = sum(1 for p in report["sentences"] if p["status"] in ("ok", "unchanged"))
    report["coverage"] = {"total": n, "edited": changed, "missing_revision": missing,
                          "extra_sent_ids": extra,
                          "coverage_rate": round((n - len(missing)) / n, 4) if n else 0.0}
    report["minimal_edit"] = {
        "changed_sentence_ratio": round(changed / n, 4) if n else 0.0,
        "char_edit_distance_total": dist_total,
        "distance_truncated": dist_trunc,
        "normalized_edit_distance": round(dist_total / src_chars, 4) if src_chars else 0.0,
        "over_edit_threshold": over_edit_threshold,
    }
    report["summary"] = {"ok": ok, "needs_review": n - ok - len(missing),
                         "missing": len(missing),
                         "issue_count": len(report["issues"]),
                         "terms_consistent": sum(1 for c in cons.values() if c["consistent"]),
                         "terms_total": len(cons),
                         "pass": not missing and not report["issues"]}
    return report


# ---------------------------------------------------------------- selftest

def selftest():
    results = []

    def check(name, cond, detail=""):
        results.append({"name": name, "pass": bool(cond), "detail": detail})

    src = ("The convolutional neural network (CNN) achieves 95.2 % accuracy on ImageNet [12], "
           "as shown in Fig. 3. Although the model may overfit, it does not exceed 1.5 GB. "
           "The loss $L = -\\sum y \\log p$ decreases by 0.03 (p < 0.05).")
    toks = protect(src)
    kinds = {t["kind"] for t in toks}
    check("protect_citation", any(t["kind"] == "citation" and "[12]" in t["text"] for t in toks))
    check("protect_figref", any(t["kind"] == "figure_ref" for t in toks))
    check("protect_equation", any(t["kind"] == "equation" for t in toks))
    check("protect_numbers", any(t["kind"] == "number_unit" and "95.2" in t["text"] for t in toks))
    check("mask_roundtrip", unmask(mask(src, toks), toks) == src)

    # sentence splitting: abbreviation guard + decimals + ZH
    parts = split_sentences("We use e.g. Adam at 1.5 GHz. It converges fast. 模型可能过拟合。然而它不超过 1.5 GB。")
    texts = [p[0] for p in parts]
    check("split_abbrev_guard", any("e.g. Adam" in t for t in texts), str(texts))
    check("split_decimal_guard", any("1.5 GHz" in t for t in texts), str(texts))
    check("split_zh", any(t.startswith("模型可能过拟合") for t in texts), str(texts))

    # hedge ladder
    check("hedge_may_level1", hedge_strength("The model may overfit.")[0] == 1)
    check("hedge_must_level3", hedge_strength("The model must overfit.")[0] == 3)
    check("hedge_plain_level0", hedge_strength("The model overfits.")[0] == 0)

    # term variant detection
    vs = detect_term_variants("Graph Neural Network is used. The graph neural network converges. GNN wins.")
    check("variant_case_detected", any(v["concept_key"] == "graph neural network" for v in vs), str(vs))

    # verify: good minimal polish passes
    s1 = "The CNN achieve 95.2 % accuracy on ImageNet [12], as shown in Fig. 3."
    s2 = "Although the model may overfit, it does not exceed 1.5 GB."
    segs = [{"sent_id": "T0001", "source_text": s1, "protected": protect(s1),
             "page": 1, "bbox": [0, 0, 1, 1]},
            {"sent_id": "T0002", "source_text": s2, "protected": protect(s2),
             "page": 1, "bbox": [0, 0, 1, 1]}]
    glossary = [{"term": "CNN", "canonical": "CNN", "count": 2, "kind": "acronym"}]
    good_edits = [{"sent_id": "T0001", "original": s1,
                   "revised": "The CNN achieves 95.2 % accuracy on ImageNet [12], as shown in Fig. 3.",
                   "edit_type": "grammar", "reason": "subject-verb agreement: CNN (singular) achieves"}]
    rep = verify(segs, good_edits, glossary,
                 polished_text=good_edits[0]["revised"] + " " + s2)
    check("verify_good_pass", rep["summary"]["pass"], json.dumps(rep["issues"], ensure_ascii=False))
    check("minimal_edit_metrics", rep["minimal_edit"]["changed_sentence_ratio"] == 0.5
          and rep["minimal_edit"]["char_edit_distance_total"] >= 1)

    # defect: number changed
    bad_num = [dict(good_edits[0], revised=good_edits[0]["revised"].replace("95.2", "96.0"))]
    rep2 = verify(segs, bad_num, glossary)
    t2 = {i["type"] for i in rep2["issues"]}
    check("detects_number_change", "number_mismatch" in t2 or "protected_token_lost" in t2, str(t2))

    # defect: hedge strengthened may -> must
    bad_hedge = [{"sent_id": "T0002", "original": s2,
                  "revised": "Although the model must overfit, it does not exceed 1.5 GB.",
                  "edit_type": "tone", "reason": "stronger claim"}]
    rep3 = verify(segs, bad_hedge, glossary)
    t3 = {i["type"] for i in rep3["issues"]}
    check("detects_hedge_strength", "hedge_strength_changed" in t3, str(t3))

    # defect: hedge dropped entirely
    bad_drop = [{"sent_id": "T0002", "original": s2,
                 "revised": "Although the model overfits, it does not exceed 1.5 GB.",
                 "edit_type": "tone", "reason": "remove hedge"}]
    rep3b = verify(segs, bad_drop, glossary)
    check("detects_hedge_drop", "hedge_strength_changed" in {i["type"] for i in rep3b["issues"]})

    # defect: negation dropped
    bad_neg = [{"sent_id": "T0002", "original": s2,
                "revised": "Although the model may overfit, it exceeds 1.5 GB.",
                "edit_type": "grammar", "reason": "simplify"}]
    rep4 = verify(segs, bad_neg, glossary)
    check("detects_negation_drop", "negation_dropped" in {i["type"] for i in rep4["issues"]})

    # defect: concessive dropped
    bad_con = [{"sent_id": "T0002", "original": s2,
                "revised": "The model may overfit, and it does not exceed 1.5 GB.",
                "edit_type": "syntax", "reason": "simplify"}]
    rep5 = verify(segs, bad_con, glossary)
    check("detects_concessive_drop", "concessive_dropped" in {i["type"] for i in rep5["issues"]})

    # defect: missing reason / bad type
    bad_log = [{"sent_id": "T0001", "original": s1,
                "revised": good_edits[0]["revised"], "edit_type": "magic", "reason": ""}]
    rep6 = verify(segs, bad_log, glossary)
    t6 = {i["type"] for i in rep6["issues"]}
    check("detects_bad_log", "edit_reason_missing" in t6 and "edit_type_not_in_vocabulary" in t6, str(t6))

    # defect: citation lost
    bad_cit = [{"sent_id": "T0001", "original": s1,
                "revised": "The CNN achieves 95.2 % accuracy on ImageNet, as shown in Fig. 3.",
                "edit_type": "punctuation", "reason": "remove bracket"}]
    rep7 = verify(segs, bad_cit, glossary)
    check("detects_citation_lost", "protected_token_lost" in {i["type"] for i in rep7["issues"]})

    # defect: term drift (canonical CNN replaced by another locked rendering)
    glossary2 = glossary + [{"term": "convolutional neural network",
                             "canonical": "卷积神经网络", "count": 1, "kind": "proper_or_domain"}]
    segs3 = segs + [{"sent_id": "T0003",
                     "source_text": "The convolutional neural network is fast.",
                     "protected": protect("The convolutional neural network is fast."),
                     "page": 1, "bbox": [0, 0, 1, 1]}]
    edits3 = good_edits + [{"sent_id": "T0003",
                            "original": "The convolutional neural network is fast.",
                            "revised": "The convolutional network is fast.",
                            "edit_type": "terminology", "reason": "shorten"}]
    rep8 = verify(segs3, edits3, glossary2)
    check("detects_term_drift", any(i["type"] == "term_missing_or_variant" for i in rep8["issues"]))

    # defect: polished.md missing a revised sentence
    rep9 = verify(segs, good_edits, glossary, polished_text=s2)
    check("detects_polished_text_gap", "polished_text_sentence_missing" in {i["type"] for i in rep9["issues"]})

    # defect: near-rewrite flagged as over-editing
    bad_over = [{"sent_id": "T0002", "original": s2,
                 "revised": "A completely different sentence about memory limits and training.",
                 "edit_type": "restructure", "reason": "rewrite"}]
    rep10 = verify(segs, bad_over, glossary)
    check("detects_over_editing", "over_editing_sentence" in {i["type"] for i in rep10["issues"]})

    n_pass = sum(1 for r in results if r["pass"])
    print(json.dumps({"selftest": "%d/%d PASS" % (n_pass, len(results)),
                      "results": results}, ensure_ascii=False, indent=1))
    return 0 if n_pass == len(results) else 1


# ---------------------------------------------------------------- CLI

def cmd_prepare(args):
    sys.path.insert(0, HERE)
    import caseio
    case, case_id, fields, notes = caseio.load_case(args.case, args.input_dir)
    os.makedirs(args.work, exist_ok=True)
    log = caseio.Logger()
    for n in notes:
        log(n)
    pdfs = caseio.find_pdfs(case, args.input_dir)
    parsed = None
    if pdfs:
        summary, parsed, md, pdir = caseio.parse_pdf(pdfs[0], args.work, render_pages=0)
        log("PDF parsed: %s status=%s" % (pdfs[0], summary.get("status")))
        sents = sentences_from_parsed(parsed)
    else:
        txts = caseio.find_files(case, args.input_dir, (".md", ".txt", ".tex"))
        if txts:
            text = caseio.read_text(txts[0])
            sents = sentences_from_text(text, os.path.basename(txts[0]))
            log("text material: %s (%d chars)" % (txts[0], len(text)))
        else:
            log("no material found")
            sents = []
    full = " ".join(s["source_text"] for s in sents)
    glossary = extract_terms(full)
    variants = detect_term_variants(full)
    if args.glossary and os.path.exists(args.glossary):
        provided = caseio.read_json(args.glossary)
        if isinstance(provided, dict):
            provided = provided.get("terms", [])
        by_term = {g["term"]: g for g in provided}
        for g in glossary:
            if g["term"] in by_term:
                g.update({k: v for k, v in by_term[g["term"]].items() if v is not None})
        for t, g in by_term.items():
            if t not in {x["term"] for x in glossary}:
                glossary.append(g)
        log("glossary merged from %s" % args.glossary)
    out = {"schema": SCHEMA, "tool_version": TOOL_VERSION, "case_id": case_id,
           "style": args.style,
           "source": {"pdf": pdfs[0] if pdfs else None,
                      "sha256": parsed["source"]["sha256"] if parsed else None},
           "sentences": sents, "glossary": glossary, "term_variants": variants,
           "counts": {"sentences": len(sents), "terms": len(glossary),
                      "variants": len(variants),
                      "protected_tokens": sum(len(s["protected"]) for s in sents)}}
    with open(os.path.join(args.work, "sentences.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.work, "glossary.json"), "w", encoding="utf-8") as f:
        json.dump(glossary, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.work, "polish_plan.md"), "w", encoding="utf-8") as f:
        f.write(build_plan(sents, glossary, variants, args.style))
    log("prepare done: %d sentences, %d terms, %d variant candidates" % (
        len(sents), len(glossary), len(variants)))
    with open(os.path.join(args.work, "prepare.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(log.lines) + "\n")
    print(json.dumps({"status": "ok" if sents else "failed",
                      "sentences": len(sents), "terms": len(glossary),
                      "variants": len(variants), "work": args.work}, ensure_ascii=False))
    return 0 if sents else 1


def cmd_verify(args):
    with open(args.sentences, "r", encoding="utf-8") as f:
        data = json.load(f)
    with open(args.edits, "r", encoding="utf-8") as f:
        edits = json.load(f)
    if isinstance(edits, dict):
        edits = edits.get("edits", [])
    glossary = data.get("glossary", [])
    if args.glossary and os.path.exists(args.glossary):
        with open(args.glossary, "r", encoding="utf-8") as f:
            glossary = json.load(f)
        if isinstance(glossary, dict):
            glossary = glossary.get("terms", [])
    polished = None
    if args.polished and os.path.exists(args.polished):
        with open(args.polished, "r", encoding="utf-8") as f:
            polished = f.read()
    rep = verify(data["sentences"], edits, glossary, polished_text=polished)
    rep["case_id"] = data.get("case_id")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(json.dumps(rep["summary"], ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--style", default=None)
    p.add_argument("--glossary", default=None)
    p.set_defaults(fn=cmd_prepare)
    v = sub.add_parser("verify")
    v.add_argument("--sentences", required=True)
    v.add_argument("--edits", required=True)
    v.add_argument("--glossary", default=None)
    v.add_argument("--polished", default=None)
    v.add_argument("--out", required=True)
    v.set_defaults(fn=cmd_verify)
    s = sub.add_parser("selftest")
    s.set_defaults(fn=lambda a: selftest())
    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
