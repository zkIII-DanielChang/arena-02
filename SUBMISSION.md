# SUBMISSION — 写作02｜学术语言润色（scipdf-polish）

## 好任务：解决什么真实问题
学术润色的高频失败不是"改得不通顺"，而是**改得不可信**：一段摘要被整段重写后限定词
消失（may→must）；术语在引言与方法之间来回漂移（Graph Neural Network / graph neural
network / GNN 混用）；中译英满是直译腔与冗余名词化；数字、单位、引用编号、图表指向被
顺手改掉；否定范围、因果与相关性区别被悄悄加强或削弱。这些错误肉眼难查，却直接改变
科学结论。本题值得做，是因为它把"润色质量"从主观通顺度，拉回到**可机械核验的不变量**：
改得对、说得像、没改坏、讲得清。

## 好作品：方案怎么用
`scipdf-polish` 把润色拆成"确定性脚手架 + Agent 润色"两层：
- **确定性层**（`polish_core.py` + `scipdf_core.py` + `caseio.py`）：
  版面解析 PDF/纯文本 → 稳定句号切分（每句带 page+bbox 或 char_span 锚点）→
  术语抽取与锁定 + 漂移候选检测 → 数字/单位/引用/公式/图表号保护标记（⟨Pxxx⟩）→
  逐句核验（保护标记存活、数字多重集、否定/因果/让步守恒、限定强度三级阶梯、
  编辑类型受控词表、修改理由完整性、原文保真、过度编辑、术语回扫、最小编辑度量）。
- **Agent 层**：按 `polish_plan.md` 逐句最小编辑，保留占位符与锁定术语，
  每处修改记 original/revised/edit_type/reason，无法忠实润色显式标 `needs_human`，绝不静默重写。
- **入口**：`scripts/run_case.py` 读 `/input/case.json`，映射全部 `output_contract` 字段，
  写 `/app/output/result.json` + `verify_report.json` + `polished.md` + `edits.md`。
  未改字段诚实标 `requires_agent`；读不出标 `unreadable/not_reported`。

输入输出、调用步骤、术语表格式、句号与锚点约定、编辑日志词表、未改标注规则、限制与自查
见 `SKILL.md` 与 `references/method.md`；最小调用示例见 `examples/minimal.md`（标明为示例）。

关键流程：prepare（分句+术语+漂移+保护+计划）→ 锁定术语 → 逐句最小编辑 → verify（自检）→ 交付。
适用条件：有 PDF 或纯文本稿件、需逐句留痕且改文须可回指原文的学术润色任务。

## 好效果：有无对比，效果如何
- **本地自测**：`polish_core.py selftest` 24/24 通过（保护/掩码往返、分句守卫、术语抽取、
  变体检测、忠实最小编辑通过、数字篡改/限定加强/因果丢失/让步丢失/术语漂移/过度编辑/
  编辑日志缺陷/改稿缺句检出）。
- **端到端实测**（合成中英混排稿件，标明为示例）：7 句全部切分；4 处忠实最小编辑核验
  `summary.pass=true`（0 缺陷、术语一致 3/3、覆盖 7/7）；对同一编辑日志人为篡改
  （50→60、may→must、删 because、删 although、术语漂移）后，核验准确报出
  `number_mismatch / protected_token_lost / hedge_strength_changed / causal_dropped /
  concessive_dropped / term_missing_or_variant`，`pass=false`。
  这证明 Skill 提供了基础 Agent 不具备的**机械自检能力**：能定位到具体句号与缺陷类型。
- **与基础 Agent 的公平对照**：由平台在 3 个固定案例上以相同输入、术语表与风格口径运行
  基础 Agent 与 Skill Agent 对照生成；本作品不预填、不伪造评测分数。
  正式案例得分以平台对照记录与复核为准。

## 诚实与边界
- 核验为启发式词表/正则，中文单字连词（但/却）、隐喻性限定可能漏检，以 `needs_review` 提示人工复核。
- 限定强度阶梯覆盖常见学术缓和词，非穷尽；同义改写若绕过词表需人工复核。
- 润色语义质量最终由 Agent 与人工把关；脚本只保证可机械核验的不变量。
- 材料缺失、扫描件无文字层、公式/表格为图片、术语表内部冲突、目标文体不明等，均在
  `status`/`uncertainty` 中如实说明，不猜测补齐、不自建页码。

## 资源清单
- `SKILL.md`（用途/触发/输入输出/流程/异常/限制/自查）
- `scripts/polish_core.py`、`scripts/run_case.py`、`scripts/caseio.py`、`scripts/scipdf_core.py`
- `references/method.md`（方法与数据协议）
- `examples/minimal.md`（最小调用示例，标明为示例）
- 依赖：Python3 标准库 + pymupdf（PDF）+ 可选 tesseract（OCR）；无网络、无模型调用。