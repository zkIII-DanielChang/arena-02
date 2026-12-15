# 最小调用示例 — scipdf-polish（示意，非正式案例结果）

> 本示例为**合成演示**，用于说明接口与完整流程，不冒充平台固定案例的输出。

## 输入材料（manuscript.md，中英混排，含故意错误）
```
We proposes a graph neural network (GNN) for node classification. The GNN achieves 95.2 % accuracy on Cora [12], as shown in Fig. 3. Although the model may overfit on small graphs, it does not exceed 1.5 GB of memory.

The graph neural network are trained for 50 epochs because convergence may be slow. The Graph Neural Network uses a learning rate of 0.001, although tuning is expensive.

由于训练数据有限，我们采用了早停的策略。该模型可能过拟合，但是内存占用不超过 1.5 GB。
```

## 调用
```bash
# 1) 准备（此时润色字段 requires_agent，status=partial）
python3 scripts/run_case.py --case /input/case.json --input-dir /input \
  --work /app/work --out /app/output --style journal

# 2) Agent 锁定术语 canonical，逐句最小编辑，写 work/edits.json + work/polished.md

# 3) 再次运行自动核验（或单独 verify）
python3 scripts/run_case.py --case /input/case.json --input-dir /input \
  --work /app/work --out /app/output --glossary /app/work/glossary.json
```

## Agent 编辑日志（work/edits.json，示意）
```json
{"edits":[
 {"sent_id":"T0001","original":"We proposes a graph neural network (GNN) for node classification.",
  "revised":"We propose a graph neural network (GNN) for node classification.",
  "edit_type":"grammar","reason":"subject-verb agreement: We propose","status":"ok"},
 {"sent_id":"T0004","original":"The graph neural network are trained for 50 epochs because convergence may be slow.",
  "revised":"The graph neural network is trained for 50 epochs because convergence may be slow.",
  "edit_type":"grammar","reason":"subject-verb agreement; keeps may/because/50","status":"ok"},
 {"sent_id":"T0005","original":"The Graph Neural Network uses a learning rate of 0.001, although tuning is expensive.",
  "revised":"The graph neural network uses a learning rate of 0.001, although tuning is expensive.",
  "edit_type":"terminology","reason":"unify case to locked glossary form","status":"ok"},
 {"sent_id":"T0006","original":"由于训练数据有限，我们采用了早停的策略。",
  "revised":"由于训练数据有限，我们采用早停策略。",
  "edit_type":"zh_en_idiom","reason":"remove redundant nominalization; keeps 由于","status":"ok"}
]}
```
未改句（T0002/T0003/T0007）不记条目，逐字保留。

## 核验输出（verify_report.json summary，示意）
```json
{"ok":7,"needs_review":0,"missing":0,"issue_count":0,
 "terms_consistent":3,"terms_total":3,"pass":true}
```
`polished.md` 按句序组装完整改稿；`edits.md` 给出原文|改文|类型|理由对照表。

## 缺陷检出演示（人为篡改后）
把 T0004 改文篡改为 "…trained for 60 epochs and convergence must be slow."、
T0005 改为 "The graph network uses a learning rate of 0.001."，核验报出：
```
number_mismatch, protected_token_lost, hedge_strength_changed,
causal_dropped, concessive_dropped, term_missing_or_variant  → pass=false
```
证明 Skill 能定位到具体句号与缺陷类型，而非只给主观通顺度评价。

## 本地实测
`python3 tests/test_arena02_e2e.py`（仓库根目录）复现上述流程：
7 句切分、4 处忠实编辑核验全绿、6 类注入缺陷全部捕获，E2E_RESULT: PASS。