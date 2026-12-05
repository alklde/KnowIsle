# 评测：把“感觉变好了”变成可比较的数字

KnowAss 的功能测试回答“代码是否还能跑”，评测回答“检索与回答是否变好”。调 chunk 大小、换
embedding、改阈值、加 rerank 之前，先跑一遍评测集，改完再跑一遍，两者对比。

评测代码在 `backend/app/evaluation/`，没有额外依赖，复用项目自己的 `retrieve`、`build_context`、
`build_messages`，因此测到的就是线上同一条链路。

## 指标

| 指标 | 含义 | 关注点 |
| --- | --- | --- |
| `hit@k` | 前 k 条结果里是否出现期望文档 | 召回能力，最直观 |
| `recall@k` | 前 k 条覆盖了期望文档的比例（支持多文档） | 多文档问题 |
| `MRR` | 第一条命中排名的倒数均值 | 排序质量，第一名命中得 1 |
| `refusal_pass_rate` | 无答案问题是否没有返回片段 | 幻觉与误召回 |
| `keyword_coverage` | 答案/片段是否包含期望关键词 | 无参考答案时的粗检 |
| `groundedness` | 评测模型判断答案是否被引用资料支撑（0–1） | 引用是否真的有用 |

`groundedness` 需要调用一次模型；模型不可用时自动退回“答案词项被资料覆盖的比例”，
报告里的 `judge` 字段会标明 `llm` 还是 `heuristic`。

## 数据集格式

JSONL，一行一条；也接受 JSON 数组。空行与 `#` 开头的行会被忽略。

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 否 | 用例标识，省略时自动生成，重复会报错 |
| `question` | 是 | 用户问题 |
| `expected_documents` | 否 | 期望命中的 document id 数组；也接受 `expected_document_ids` |
| `expected_keywords` | 否 | 期望出现在片段/答案里的关键词；也接受 `keywords` |
| `should_refuse` | 否 | 语料中无答案，期望不返回片段或明确拒答 |
| `reference_answer` | 否 | 参考答案，仅用于人工核对，当前不参与自动打分 |
| `mode` | 否 | 预留字段，默认 `query` |

示例见 `backend/evaluation/datasets/example.jsonl`。**复制后必须把 `<document-id>` 换成真实 id**，
否则所有用例都会 miss。document id 可以从 `GET /api/v1/documents` 或工作区文档列表拿到。

## 运行

在 API 容器内执行（与线上共用数据库与 Provider 配置）：

```bash
docker compose exec api python -m app.evaluation.runner \
  --dataset evaluation/datasets/example.jsonl \
  --workspace-id <workspace-id>
```

本地开发也可以：

```bash
cd backend
python -m app.evaluation.runner --dataset evaluation/datasets/example.jsonl \
  --workspace-id <workspace-id> --ks 1,3,5
```

常用参数：

| 参数 | 作用 |
| --- | --- |
| `--ks 1,3,5` | hit@k 的 k 列表 |
| `--top-n 5` | 覆盖工作区的 top_n |
| `--generation` | 同时跑“检索 → 生成”，输出回答与引用 |
| `--no-judge` | 生成评测不做 LLM 打分，只用关键词覆盖 |
| `--json report.json` | 保存逐条明细，便于前后对比 |
| `--min-hit-at 3 --min-hit-rate 0.8` | 回归门槛：hit@3 低于 0.8 时退出码 1 |
| `--min-mrr 0.7` | MRR 门槛 |
| `--min-groundedness 0.8` | 引用支撑度门槛（需 `--generation`） |

或者用 Makefile：

```bash
make eval DATASET=evaluation/datasets/example.jsonl WORKSPACE_ID=<id> \
  EVAL_ARGS="--generation --min-groundedness 0.8"
```

## 建议的回归流程

1. 准备 20–50 条真实问题，覆盖：单文档事实、跨文档对比、无答案、术语/缩写。
2. 在当前配置上跑一次，保存 `--json baseline.json`，作为基线。
3. 每次改检索（chunk、embedding、阈值、rerank、混合检索）后重跑，对比 `summary` 与逐条 `cases`。
4. 把稳定的门槛命令放进 CI；没有 CI 时至少写进发布检查清单。
5. groundedness 只作为信号，不要单独作为发布门槛——评测模型本身也有偏差，抽样人工复核更可靠。

## 注意

- 评测集要独立于调参样本，否则指标会虚高；建议留一部分问题只看不改。
- `should_refuse` 用例的通过条件是“没有检索到片段”或回答包含“无法确定/资料中没有”等明确拒答，
  这两种都算过；模型答非所问但仍给引用会判失败。
- 生成评测默认使用工作区当前 LLM 配置；用便宜模型做 judge 也可以，但要固定模型版本再比较分数。
- 评测会真实调用 embedding/LLM，有成本；检索评测只调用 embedding。
