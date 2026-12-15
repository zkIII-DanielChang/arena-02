#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py — execute the scipdf-polish skill on one official case.

Pipeline (deterministic parts run here; the polishing itself is agent work):
  1. prepare: parse material -> sentences + glossary + protected tokens +
     variant candidates + polish_plan.md
  2. map every output_contract field; the polished manuscript / edit log
     fields -> requires_agent with the exact plan and sentences to edit
  3. if edits.json already exists in work dir (agent produced it), run verify,
     assemble the editable polished manuscript, attach the report

Honesty: nothing is invented. Sentences the agent cannot polish faithfully are
kept unchanged and logged needs_human; missing material -> status failed with
an explicit uncertainty entry. No prepared answers.

Usage:
  python3 scripts/run_case.py [--case /input/case.json] [--input-dir /input]
                              [--work /app/work] [--out /app/output]
                              [--style journal] [--glossary PATH]
"""

import argparse
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import caseio  # noqa: E402
import polish_core as pc  # noqa: E402


def assemble_polished(sentences, edits):
    """Rebuild the full manuscript in sentence order, applying logged revisions.

    Sentences with no edit entry are kept verbatim. This is an editable draft;
    paragraph breaks are not inferred beyond sentence boundaries.
    """
    ed_by_id = {}
    for e in edits:
        ed_by_id[e.get("sent_id")] = e  # last entry wins, matching verify
    parts = []
    for s in sentences:
        e = ed_by_id.get(s["sent_id"])
        rev = e.get("revised") if e else None
        parts.append(rev if rev is not None else s["source_text"])
    return " ".join(parts)


def edits_md(sentences, edits):
    """Human-readable original | revised | type | reason table (讲得清)."""
    ed_by_id = {}
    for e in edits:
        ed_by_id[e.get("sent_id")] = e
    lines = ["# Edit log (original | revised | type | reason)", "",
             "| sent_id | original | revised | edit_type | reason | status |",
             "|---|---|---|---|---|---|"]
    for s in sentences:
        e = ed_by_id.get(s["sent_id"])
        if not e:
            continue
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            s["sent_id"],
            (e.get("original") or s["source_text"]).replace("|", "\\|"),
            (e.get("revised") or "").replace("|", "\\|"),
            e.get("edit_type") or "-",
            (e.get("reason") or "").replace("|", "\\|"),
            e.get("status") or "ok"))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--style", default=None)
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--ocr", default="auto")
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)
    log = caseio.Logger()
    case, case_id, fields, notes = caseio.load_case(args.case, args.input_dir)
    for n in notes:
        log(n)
    result = caseio.base_result(case_id, "scipdf-polish", pc.TOOL_VERSION)

    # ---- prepare
    class A:
        pass
    pa = A()
    pa.case, pa.input_dir, pa.work = args.case, args.input_dir, args.work
    pa.style, pa.glossary = args.style, args.glossary
    try:
        pc.cmd_prepare(pa)
    except Exception as e:
        log("prepare crashed: %s" % e)
        log(traceback.format_exc())
        result["reasons"].append("prepare exception: %s" % e)
        result["uncertainty"].append({"issue": "prepare_exception", "detail": str(e)})
        caseio.fill_unmapped(result, fields, {})
        caseio.write_result(args.out, result, log.lines)
        return 1
    seg_path = os.path.join(args.work, "sentences.json")
    if not os.path.exists(seg_path):
        result["reasons"].append("no sentences produced; material missing or unreadable")
        result["uncertainty"].append({"issue": "material_missing"})
        caseio.fill_unmapped(result, fields, {})
        caseio.write_result(args.out, result, log.lines)
        return 1
    data = caseio.read_json(seg_path)
    sents, glossary = data["sentences"], data["glossary"]
    log("prepared %d sentences, %d glossary terms, %d variant candidates" % (
        len(sents), len(glossary), len(data.get("term_variants", []))))
    result["sources"] = [data["source"]] if data.get("source", {}).get("pdf") else []
    result["status"] = "partial"  # polishing itself pending agent
    result["reasons"] = ["deterministic preparation complete; polishing requires agent"]

    # ---- verify if agent edits already present
    ed_path = os.path.join(args.work, "edits.json")
    polished_path = os.path.join(args.work, "polished.md")
    verify_report = None
    edits = []
    polished_text = None
    if os.path.exists(ed_path):
        edits = caseio.read_json(ed_path)
        if isinstance(edits, dict):
            edits = edits.get("edits", [])
        if os.path.exists(polished_path):
            polished_text = caseio.read_text(polished_path)
        else:
            polished_text = assemble_polished(sents, edits)
            with open(polished_path, "w", encoding="utf-8") as f:
                f.write(polished_text)
            log("polished.md assembled from edit log (agent did not supply full text)")
        verify_report = pc.verify(sents, edits, glossary, polished_text=polished_text)
        verify_report["case_id"] = case_id
        with open(os.path.join(args.out, "verify_report.json"), "w", encoding="utf-8") as f:
            json.dump(verify_report, f, ensure_ascii=False, indent=1)
        with open(os.path.join(args.out, "polished.md"), "w", encoding="utf-8") as f:
            f.write(polished_text)
        with open(os.path.join(args.out, "edits.md"), "w", encoding="utf-8") as f:
            f.write(edits_md(sents, edits))
        log("verify: %s" % json.dumps(verify_report["summary"], ensure_ascii=False))
        result["status"] = "success" if verify_report["summary"]["pass"] else "partial"
        result["change_log"].append("agent edits verified; %d issue(s)" %
                                    verify_report["summary"]["issue_count"])
        for i in verify_report["issues"]:
            result["uncertainty"].append(dict(i, origin="verify"))
    else:
        log("edits.json not present; polishing fields marked requires_agent")

    # ---- map contract fields
    plan_md = caseio.read_text(os.path.join(args.work, "polish_plan.md"))
    mapped = {}
    for f in fields:
        n = f.lower()
        if n in ("case_id", "caseid", "id"):
            mapped[f] = case_id
        elif "glossary" in n or "term" in n or "术语" in f:
            mapped[f] = glossary
        elif "variant" in n or "drift" in n or "漂移" in f or "变体" in f:
            mapped[f] = data.get("term_variants", [])
        elif "edit" in n or "修改" in f or "change" in n or "diff" in n or "对照" in f or "revision" in n:
            if verify_report is not None:
                mapped[f] = {"edits": edits, "log_markdown": edits_md(sents, edits),
                             "verify_summary": verify_report["summary"]}
            else:
                mapped[f] = {"status": "requires_agent",
                             "instruction": "Log every change in work/edits.json as "
                                            "{sent_id, original, revised, edit_type, reason}; "
                                            "use the controlled edit_type vocabulary; then re-run run_case."}
        elif "polish" in n or "润色" in f or "manuscript" in n or "稿件" in f or "产物" in f \
                or "polished" in n or "text" in n or "改稿" in f or "draft" in n:
            if verify_report is not None:
                mapped[f] = {"polished_text": polished_text,
                             "verify_summary": verify_report["summary"]}
            else:
                mapped[f] = {"status": "requires_agent",
                             "instruction": "Polish every sentence in polish_plan.md with minimal edits; "
                                            "keep ⟨Pxxx⟩ placeholders and locked glossary; write work/edits.json "
                                            "and work/polished.md then re-run run_case."}
        elif "verif" in n or "check" in n or "核验" in f or "自检" in f or "audit" in n:
            mapped[f] = verify_report or {"status": "requires_agent",
                                          "instruction": "Run verify after polishing."}
        elif "plan" in n or "workflow" in n or "流程" in f:
            mapped[f] = {"format": "markdown", "text": plan_md}
        elif "sentence" in n or "segment" in n or "句子" in f or "分句" in f:
            mapped[f] = {"sentences": [{k: s.get(k) for k in
                                        ("sent_id", "page", "bbox", "char_span", "kind",
                                         "source_text")} for s in sents],
                         "note": "stable sent ids; anchors are PDF page+bbox or char spans"}
        elif "evidence" in n or "source" in n or "anchor" in n or "证据" in f or "来源" in f or "映射" in f:
            mapped[f] = [{"sent_id": s["sent_id"], "page": s.get("page"),
                          "bbox": s.get("bbox"), "char_span": s.get("char_span"),
                          "protected": s.get("protected", [])} for s in sents]
        elif "uncertaint" in n or "limitation" in n or "不确定" in f or "边界" in f or "缺口" in f:
            mapped[f] = result["uncertainty"]
        elif "status" in n:
            mapped[f] = result["status"]
        elif "summary" in n or "概览" in f or "coverage" in n or "覆盖" in f:
            mapped[f] = dict(data["counts"],
                             **(verify_report["coverage"] if verify_report else {}))
    caseio.fill_unmapped(result, fields, mapped)
    if not fields:
        result["sentences"] = sents
        result["glossary"] = glossary
        result["note"] = "case declared no output_contract; default structure provided"
    # copy inspectable artifacts
    import shutil
    for name in ("sentences.json", "glossary.json", "polish_plan.md", "prepare.log",
                 "edits.json", "polished.md"):
        src = os.path.join(args.work, name)
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(args.out, name))
    caseio.write_result(args.out, result, log.lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())