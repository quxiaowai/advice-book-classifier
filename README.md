# Advice Book Classifier

一个把格言体/箴言体文本整理成结构化分类结果的小项目。

这个项目起点很简单：我想把《宝贵的人生建议》这类“短句很多、主题交叉、结构松散”的文本，整理成更方便检索、阅读和导入 Notion 的形式。它也是我第一个由兴趣驱动、从零摸索完成的个人项目。

## 项目做什么

这套脚本会把一本已经转成 `txt` 的格言体书籍，处理成：

- 按条切分的结构化数据
- AI 批量打标签后的分类结果
- 按主分类/子分类导出的 Markdown
- 适合导入 Notion 的 CSV 和汇总 Markdown

整体流程：

`TXT -> 切分建议 -> 生成/读取 taxonomy -> AI 分类 -> 导出 Markdown / CSV / Notion 文件`

## 为什么这样做

这类书有几个典型特点：

- 每条内容很短，但语义不止一个层面
- 目录不一定适合二次检索
- 同一条建议常常同时涉及“关系、行动、心态、决策”

如果完全手工整理，很耗时；如果直接用传统关键词分类，效果又不够稳定。这个项目选择了“规则预处理 + 大模型分类”的折中方案。

## 核心能力

- 自动识别条目分隔符并切出单条建议
- 清洗前言、序言、日期、致谢等非正文内容
- 支持固定 taxonomy 或 AI 生成 taxonomy
- 批量调用 OpenAI-compatible API 生成：
  - 主分类
  - 子分类
  - 标签
  - 摘要
- 导出适合阅读和管理的结果文件

## 项目结构

```text
.
├─ kk_book_pipeline.py
├─ kk_taxonomy.seed.json
├─ .env.example
├─ README.md
└─ README-kk-book-pipeline.md
```

说明：

- `kk_book_pipeline.py`
  - 主脚本，负责提取、分类、导出
- `kk_taxonomy.seed.json`
  - 一份现成可用的分类体系
- `.env.example`
  - API 配置示例
- `README-kk-book-pipeline.md`
  - 更偏操作流程的中文说明

## 快速开始

### 1. 配置环境变量

复制 `.env.example` 为 `.env`，并填写：

```env
OPENAI_API_KEY="your_api_key"
OPENAI_MODEL="gpt-5.4"
OPENAI_BASE_URL="https://api.openai.com/v1"
```

### 2. 提取条目

```powershell
python .\kk_book_pipeline.py extract `
  --input ".\your-book.txt" `
  --output ".\data\raw_entries.jsonl"
```

### 3. 批量分类

```powershell
python .\kk_book_pipeline.py classify `
  --entries ".\data\raw_entries.jsonl" `
  --taxonomy ".\kk_taxonomy.seed.json" `
  --output ".\data\classified_entries.jsonl" `
  --batch-size 25
```

### 4. 导出结果

```powershell
python .\kk_book_pipeline.py export-md `
  --classified ".\data\classified_entries.jsonl" `
  --output-dir ".\output"
```

## 关于数据与版权

这个仓库默认**不提交**以下内容：

- 原始书籍文本
- API 密钥
- 自动生成的分类结果

原因有两个：

1. 避免把敏感配置公开到 GitHub。
2. 避免上传可能涉及版权的原书内容或整理后的全文衍生内容。

如果你要在自己的环境里复现，请使用你自己合法持有、可处理的文本资料。

## 后续想法

- 把当前同步分类改成并发批处理
- 为低置信度条目增加二次复核机制
- 增加更稳定的 taxonomy 评估与修正流程
- 做一个更适合长期整理的 Notion 数据库模板

## 纪念

这是一个很小但对我很重要的项目。它不是为了“做一个完美产品”，而是为了把一个模糊的兴趣，真正变成一套可以运行、可以复盘、可以分享的东西。
