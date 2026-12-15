---
name: scipdf-polish
description: >-
  Evidence-anchored academic language polishing skill. Splits a manuscript
  (PDF or plain text, ZH/EN/mixed) into stable sentences, extracts and locks a
  domain glossary, detects terminology drift candidates, protects
  numbers/units/citations/equations/figure refs with placeholders, and
  mechanically verifies the agent's edits for minimal-edit discipline,
  terminology consistency, and preservation of hedge strength, negation,
  causal/concessive relations and numeric facts. Use when polishing academic
  prose (grammar, terminology, register, semantic preservation, ZH-EN idiom)
  and every change must be logged with original/revised/type/reason so a
  reviewer can judge whether it should have been made.
---

# scipdf-polish — 学术语言润色（最小编辑 · 术语一致 · 语义守恒 · 逐句留痕）

把一份真实稿件润色成**可核验的改稿 + 逐句修改清单**，而不是整段重写或只给写作建议。
确定性脚本负责"分句、抽术语、检测漂移、保护标记、核验"，LLM Agent 负责"润色"本身；
两者分工保证题目要求的四个性质：**改得对、说得像、没改坏、讲得清**。

## 何时触发
- 需要润色论文/摘要/基金申请书/审稿回复的语法、搭配、标点、语域，且每处修改要能回溯原文。
- 需要全篇统一术语（中英文写法、缩写首现、大小写/连字符），消除跨章节漂移。
- 需要守住限定强度（may≠must）、否定范围、因果与相关性区别、数据/单位/引用/图表指向。
- 需要中英混排稿件的直译腔/冗余名词化修正，且保留原意。
- **不触发**：纯内容问答、事实查询、无改写意图的讨论——不擅自改写用户文本。

## 输入
- `/input/case.json`：含 `case_id`、任务说明、`output_contract` 字段、材料引用。
- `/input/` 下实际材料：PDF（优先，版面解析）或 `.md/.txt/.tex` 纯文本（含中英混排）。
- 可选 `--glossary`：用户术语表（JSON，`term`→`canonical`），合并并锁定。
- 可选 `--style`：目标文体（journal/thesis/grant/review-reply），影响语域判断。

## 输出（写入 `/app/output/`）
- `result.json`：全部 `output_contract` 字段 + `case_id` + 诚实 `status`/`sources`/
  `uncertainty`/`change_log`。润色字段在未改时标 `requires_agent`。
- `sentences.json`/`glossary.json`/`polish_plan.md`：可复核中间产物（稳定句号 T0001…，
  每句带 page+bbox 或 char_span 锚点与保护标记）。
- `verify_report.json`：逐句核验报告（保护标记存活、数字多重集、否定/因果/让步守恒、
  限定强度阶梯、编辑类型受控词表、修改理由完整性、原文保真、过度编辑、术语回扫、覆盖率、最小编辑度量）。
- `polished.md`：可继续编辑的完整改稿（按句序组装，未改句逐字保留）。
- `edits.md`：原文|改文|类型|理由|状态 对照表（讲得清）。

## 调用流程（Agent 按此执行）
1. **准备**：`python3 scripts/run_case.py --case /input/case.json --input-dir /input
   --work /app/work --out /app/output --style journal`
   生成 `sentences.json`、`glossary.json`（候选术语+变体）、`polish_plan.md`（润色规则+
   术语表+逐句原文/掩码）。此时润色字段标 `requires_agent`，`status=partial`。
2. **锁定术语**：Agent 审阅 `glossary.json`，为每个术语填写 `canonical` 规范形并写回
   （或 `--glossary` 传入）；对 `term_variants` 漂移候选裁定唯一规范形。一经锁定全篇统一。
3. **逐句润色**：Agent 按 `polish_plan.md` 处理**每一句**，保持 `sent_id` 不变；
   **最小编辑**——只改真实错误（语法/句法/搭配/标点）、统一锁定术语、调整语域，
   不为改写而改写；**逐字保留所有 ⟨Pxxx⟩ 占位符**；守住否定范围、限定强度、因果与
   相关性区别、条件与量词。每处修改写入 `/app/work/edits.json`：
   `{"edits":[{"sent_id","original","revised","edit_type","reason","status"}]}`。
   `edit_type` 用受控词表：grammar/syntax/collocation/punctuation/terminology/tone/
   register/semantic_preservation/zh_en_idiom/restructure/other。未改句不记条目。
   无法忠实润色的句保持原样并标 `status=needs_human` 写原因，绝不猜测事实。
   完整改稿写 `/app/work/polished.md`（句序与原文一致）；不提供时由 run_case 按编辑日志组装。
4. **核验**：再次运行 `run_case.py`（检测到 edits.json 即自动核验），或
   `python3 scripts/polish_core.py verify --sentences /app/work/sentences.json
   --edits /app/work/edits.json --glossary /app/work/glossary.json
   --polished /app/work/polished.md --out /app/output/verify_report.json`。
   `summary.pass` 为真表示无缺陷；否则按 `issues` 逐句修订后重核。
5. **交付**：`result.json` 汇总改稿、编辑日志、术语表、核验报告、证据锚点与不确定性。

## 关键方法
- **分句与锚点**：`split_sentences()` 中文按 。！？；，英文按 .!?+空白+大写/数字/CJK，
  带缩写守卫（e.g./et al./Fig. 等）与小数点守卫；`sentences_from_text/parsed()` 给稳定
  句号与 char_span 或 page+bbox 锚点。
- **保护标记**：`protect()` 按 公式→引用→图表号→数字单位 抽不重叠 token，`mask()` 用
  ⟨Pxxx⟩ 占位。改文必须逐字保留占位符或原 token，否则报 `protected_token_lost`。
- **限定强度阶梯**：`hedge_strength()` 三级（3 必然/证明，2 很可能，1 可能/大约）。
  改前改后等级变化报 `hedge_strength_changed`；同级换词报 `hedge_marker_replaced` 提示确认。
- **关系守恒**：否定/因果/让步正则对比原改文，原文有而改文无报 `*_dropped`；
  否定凭空增加报 `negation_added`。数字多重集不一致报 `number_mismatch`。
- **术语一致回扫**：`check_term_consistency()` 对每个锁定术语检查全篇规范形，
  变体或缺失报 `term_missing_or_variant`；`detect_term_variants()` 预检大小写/连字符/缩写漂移。
- **最小编辑度量**：`levenshtein()` 逐句字符编辑距离；改动句占比、归一化编辑距离、
  超阈值（默认 0.6）报 `over_editing_sentence`，防整段重写。
- **编辑日志完整性**：缺类型/类型不在词表/缺理由/原文不匹配/重复条目/未知句号分别报错。

## 异常与诚实处理
- 无材料/解析失败：`status=failed`，`uncertainty` 记 `material_missing`。
- 扫描件无文字层：`scipdf_core` 走 OCR（`--ocr auto`）；仍读不出标 `unreadable`。
- 纯文本无页码：锚点用 `char_span`+`origin`，明确说明无页码，不自建。
- 未改字段：标 `requires_agent` 给确切指令，不猜测补齐。
- 术语表内部冲突、目标文体不明：在 `polish_plan.md` 与 `uncertainty` 中提示，交 Agent/人工裁定。
- 公式/表格为图片、引用无法解析：`uncertainty` 逐项说明，不伪造。

## 依赖与限制
- Python 3 标准库；PDF 解析需 `pymupdf`（可选 `tesseract` OCR）。无网络、无模型调用。
- 核验为**启发式词表/正则**：中文单字连词（但/却）、隐喻性限定可能漏检，属已知局限，
  以 `needs_review` 提示人工确认，不声称语义级完备。
- 限定强度阶梯覆盖常见学术缓和词，非穷尽；同义改写若绕过词表需人工复核。
- 润色质量最终由 Agent 与人工把关；脚本只保证可机械核验的不变量。

## 自查
`python3 scripts/polish_core.py selftest`（24 项断言：保护/掩码往返、分句守卫、术语抽取、
变体检测、忠实最小编辑通过、数字篡改/限定加强/因果丢失/让步丢失/术语漂移/过度编辑/
编辑日志缺陷/改稿缺句检出）。