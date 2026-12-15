# scipdf-polish — 学术语言润色 Skill（最小编辑 · 术语一致 · 语义守恒 · 逐句留痕）

把一份真实稿件润色成**可核验的改稿 + 逐句修改清单**：确定性脚本负责分句、抽术语、
检测漂移、保护标记（数字/单位/引用/公式/图表号）与改后核验，LLM Agent 负责润色本身，
共同保证 **改得对、说得像、没改坏、讲得清**。

Agentic Science Playground 题目「写作02｜学术语言润色」（product-arena-02-7051d92d）参赛作品。

## 仓库内容

| 文件 | 说明 |
|---|---|
| `SKILL.md` | Skill 本体：触发条件、调用流程、输入输出契约、异常处理 |
| `scripts/polish_core.py` | 确定性核心：`prepare` / `verify` / `selftest`（24 项断言） |
| `scripts/run_case.py` | 案例入口：装载材料 → 映射 output_contract → 核验 → 写 result.json |
| `scripts/caseio.py` | 九题共用案例 I/O 底座 |
| `scripts/scipdf_core.py` | PDF 版面解析核心（可选依赖 pymupdf） |
| `references/method.md` | 方法与数据协议、核验不变量清单 |
| `examples/minimal.md` | 最小调用示例（合成演示，已标明为示例） |
| `SUBMISSION.md` | 提交说明与文件清单 |

## 快速开始

```bash
python scripts/polish_core.py selftest   # 24 项合成断言自检
```

完整调用步骤（prepare → 锁定术语 → Agent 逐句最小编辑 → verify → result.json）见 `SKILL.md`。

## 依赖

Python 3.10+ 标准库即可运行纯文本材料；PDF 材料解析另需 `pymupdf`
（OCR 可选 Tesseract）。无网络调用、无模型调用、无预制答案。