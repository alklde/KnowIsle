# RAG 流水线

## 1. 理论要点

RAG（Retrieval-Augmented Generation）不是"把文档塞进模型"，而是：

1. 把文档切成**可检索的片段**；
2. 把片段转成**向量**并存入向量库；
3. 查询时只取回**少量最相关片段**；
4. 把片段作为**上下文**拼进 prompt，让模型基于证据作答。

模型本身并不知道文档内容，也不知道文档存在。回答质量取决于：分块质量、元数据、embedding 模型、检索策略、上下文组装。

## 2. 摄入阶段（Ingestion）

```
上传 / 采集 → 存原件或 Markdown → 文档记录(uploaded)
   → Worker: 类型识别 → 解析 → 清洗 → 元数据
   → 分块 → embedding 缓存查重 → 批量嵌入
   → 向量库 upsert (payload 含元数据)
   → 状态 embedded / failed

采集器（web / youtube / github / confluence）先产出 Markdown，
与上传文档共用后续分块与嵌入流程；相同正文按内容哈希去重。
```

### 2.1 解析器

| 类型 | 解析器 |
|---|---|
| PDF | pdfplumber / pypdf；扫描件走 OCR（pytesseract） |
| DOCX | python-docx |
| XLSX | openpyxl |
| PPTX | python-pptx |
| Markdown / TXT | 文本 + 结构标题 |
| HTML | trafilatura，失败回退 BeautifulSoup（采集器与上传共用） |
| URL / 在线文档 | 采集器：网页（可同站一层爬取）、YouTube 字幕、GitHub 仓库、Confluence |
| 音频 | faster-whisper 转写 |
| 代码 | 纯文本 + 语言元数据 |

每个解析器返回 `ParsedDocument { text, metadata, warnings }`，解析失败不中断，记录 warning。

### 2.2 清洗

- 去除页眉页脚、导航、重复空行、广告模板；
- 规范化空白与换行；
- 保留标题层级，用于分块与引用定位。

### 2.3 分块

- 默认：递归字符分块，`chunk_size=1000` 字符，`overlap=150`；
- token 感知：用 tiktoken 计算，确保不超过 embedding 输入上限；
- 优先在段落/标题/句子边界切分；
- 每个 chunk 携带元数据：`document_id, chunk_index, title, source, page, section`。

> 分块策略是检索质量的第一杠杆。技术文档可减小 chunk；叙述性文档可增大并结合重排。

### 2.4 Embedding 与缓存

- 调用配置的 Embedding Provider（默认 Ollama `nomic-embed-text`）；
- 缓存键：`sha256(text + embedder_id)`，命中则复用向量；
- 批量请求，失败重试（指数退避）；
- 向量维度写入 collection 配置，维度不一致时报错并提示重建。

## 3. 查询阶段（Retrieval + Generation）

```
用户问题
  → [Attach] 若为线程附件，全文进上下文
  → query embedding
  → 向量检索 top_n*4 候选（相似度阈值过滤）
  → [hybrid_enabled] BM25 关键词检索 → RRF 融合
  → [rerank_enabled] CrossEncoder 重排
  → 去重 + token 预算裁剪
  → 组装上下文（带 [source:N]）
  → system + 历史窗口 + user
  → LLM 流式生成
  → 返回答案 + citations + usage
```

### 3.1 检索参数（工作区级）

| 参数 | 默认 | 说明 |
|---|---|---|
| `top_n` | 5 | 最终送入上下文的片段数 |
| `similarity_threshold` | 0.2 | 低于阈值丢弃 |
| `rerank_enabled` | false | 是否用 CrossEncoder 重排（镜像已内置 sentence-transformers） |
| `hybrid_enabled` | false | 向量 + BM25 关键词检索，使用 RRF 融合 |
| `max_context_tokens` | 3000 | 上下文 token 预算 |
| `history_max_tokens` | 2000 | 历史窗口预算 |

### 3.2 混合检索与重排

- 混合检索：dense 向量候选 + BM25 关键词候选，按 Reciprocal Rank Fusion（k=60）合并；中文按单字 + 二元组、英文/数字按词切分。
- 关键词扫描上限 5000 个 chunk；超出时记录 warning，建议大规模知识库改用 Qdrant sparse vector。
- 重排：`RERANKER_PROVIDER=cross_encoder` 时懒加载 `BAAI/bge-reranker-base`，失败自动回退融合顺序。
- 引用中的 `score` 在混合模式下取 dense 分数或归一化 BM25 分数；融合分数保存在 `rrf_score`。

### 3.3 上下文组装

```
[来源 1] 文档《xxx》第 3 页
<chunk 文本>

[来源 2] 文档《yyy》第 1 节
<chunk 文本>
...
```

- 按融合分数/重排分数排序；
- 去除重复或高度重叠片段；
- 达到 token 预算即停止；
- 每个片段保留 `source_id` 映射，用于回答引用。

### 3.4 系统提示词

```
你是一个严格的私有知识助手。只能依据提供的"参考资料"回答。
如果资料不足以回答，请明确说"根据现有资料无法确定"，不要编造。
回答时在相关句末使用 [来源 N] 标注引用。
```

工作区可自定义 system prompt，系统约束始终追加。

### 3.5 引用

- 检索结果附带 `source_id`、文档标题、页码/章节；
- 模型输出中的 `[来源 N]` 映射到 `citations[]`；
- 消息落库时保存 `citations`，前端右侧展示来源卡片并可跳转原文。

## 4. 两种文档模式

| 模式 | 作用域 | 是否嵌入 | 上下文 | 适用 |
|---|---|---|---|---|
| Attach | 线程 | 否 | 全文（受窗口限制） | 一次性阅读、临时材料 |
| Embed | 工作区 | 是 | 检索片段 | 长期知识库、反复查询 |

## 5. 质量评估

- 构建小型 QA 集（问题 + 标准答案 + 相关文档）；
- 指标：`hit@k`（相关片段是否召回）、`citation_accuracy`、`faithfulness`（是否忠于资料）、延迟、token 成本；
- 调参顺序：清洗 → 分块 → embedding → top_n/threshold → 重排。

## 6. 常见问题

| 现象 | 可能原因 | 对策 |
|---|---|---|
| 模型说不知道 | 未嵌入 / 检索未命中 | 检查文档状态、阈值、embedding 模型 |
| 回答张冠李戴 | 分块过大/过小、噪声 | 调整分块、清洗、加元数据过滤 |
| 引用缺失 | prompt 未约束 | 强化引用指令、后处理校验 |
| 数值统计错误 | 向量检索不做计算 | 用工具/SQL 先算再注入 |
| 中文效果差 | embedding 不匹配 | 换多语言 embedding（bge-m3 / e5） |
