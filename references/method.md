# 方法与数据协议 — scipdf-polish

## 设计立场
确定性脚本做"切分、抽术语、检测漂移、保护标记、核验、组装"，LLM Agent 做"润色"本身。
脚本不调用模型、不联网、不预置答案；所有正式案例内容由平台在运行时提供。

## 数据流
```
/input/case.json + 材料(PDF/md/txt/tex)
  → prepare: sentences.json (稳定句号+锚点+保护标记)
             glossary.json  (候选术语, canonical 待 Agent 锁定)
             term_variants  (大小写/连字符/缩写漂移候选)
             polish_plan.md (润色规则+术语表+逐句原文/掩码)
  → Agent: 锁定 canonical → 逐句最小编辑 → work/edits.json + work/polished.md
  → verify: verify_report.json (逐句不变量+全篇术语回扫+最小编辑度量)
  → /app/output/result.json (全部 output_contract 字段+诚实状态)
```

## 句级数据结构（sentences.json）
```json
{"sent_id":"T0001","para_no":1,"kind":"sentence","page":null,"bbox":null,
 "char_span":[0,63],"origin":"manuscript.md","source_text":"...","source_lang":"en",
 "protected":[{"id":"P001","kind":"number_unit","text":"95.2 %","start":30,"end":36}]}
```
PDF 材料用 `sentences_from_parsed()`，锚点为 block 的 page+bbox；纯文本用
`sentences_from_text()`，锚点为 char_span+origin。句号按出现顺序稳定编号。

## 编辑日志结构（work/edits.json）
```json
{"edits":[{"sent_id":"T0001","original":"We proposes ...","revised":"We propose ...",
 "edit_type":"grammar","reason":"subject-verb agreement","status":"ok"}]}
```
- `edit_type` 受控词表（11 项）：grammar, syntax, collocation, punctuation,
  terminology, tone, register, semantic_preservation, zh_en_idiom, restructure, other。
- 未改句不记条目；无法忠实润色记 `status=needs_human`+原因，改文保持原样。
- 同一句多条编辑取最后一条，并报 `duplicate_edit_entries` 提示。

## 核验不变量（verify）
| 检查 | 触发条件 | issue 类型 |
|---|---|---|
| 保护标记存活 | 改文缺原 token 且缺 ⟨Pxxx⟩ | protected_token_lost |
| 数字多重集 | 原改文数字集合不等 | number_mismatch |
| 否定守恒 | 原有改无 / 原无改有 | negation_dropped / negation_added |
| 因果守恒 | 原有改无 | causal_dropped |
| 让步守恒 | 原有改无 | concessive_dropped |
| 限定强度 | 三级阶梯等级变化 | hedge_strength_changed |
| 限定换词 | 同级但标记集合不同 | hedge_marker_replaced |
| 编辑类型 | 缺失/不在词表 | edit_type_missing / edit_type_not_in_vocabulary |
| 修改理由 | 空白 | edit_reason_missing |
| 原文保真 | original 与源句不符 | edit_original_mismatch |
| 人工确认 | status=needs_human | declared_needs_human |
| 过度编辑 | 句级编辑距离/源长 > 0.6 | over_editing_sentence |
| 术语回扫 | 锁定术语规范形缺失/变体 | term_missing_or_variant |
| 改稿完整 | polished.md 缺某改句 | polished_text_sentence_missing |
| 句号合法 | 编辑指向未知句号 | edit_unknown_sent_id |
| 改文存在 | 条目无 revised | edit_revision_missing |

`summary.pass = 无 missing 且 issues 为空`。`minimal_edit` 给出改动句占比、
字符编辑距离总和、归一化编辑距离（截断上限 4000 字符/句，超限标 distance_truncated）。

## 限定强度阶梯（HEDGE_LEVELS）
- 级 3（必然/强断言）：must, will, certainly, prove, demonstrate, confirm, 必然, 证明…
- 级 2（很可能）：probably, likely, expected to, 很可能, 大概率, 预计…
- 级 1（可能/缓和）：may, might, could, suggest, approximately, at least, 可能, 大约, 似乎…
- 级 0：无标记。取句中最高级；原改文等级不同即视为强度改变（没改坏）。

## 术语治理
- `extract_terms()`：缩写定义（full form (ACRO)）、大写短语（≥2 次）、高频领域 bigram（≥3 次）。
- `detect_term_variants()`：同一小写词序列的大小写/连字符/空格变体分组（剔除首尾停用词，
  仅多词概念）；缩写大小写变体单独分组。供 Agent 裁定唯一 canonical。
- `check_term_consistency()`：对每个已锁定 canonical 的术语，凡源句含该概念而改文缺规范形即报漂移。

## 诚实契约
- 不发明内容；未映射契约字段 → `{"status":"requires_agent","instruction":...}`。
- 每个抽取值带 page/bbox 或 char_span/origin 锚点。
- 解析失败/读不出在 status+uncertainty 如实说明；不伪造页码、不补造数据。
- 示例输出标明为示例，不冒充正式案例结果；不预填评测分数。