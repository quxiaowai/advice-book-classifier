# 《宝贵的人生建议》整理流程

这套脚本适合你现在的目标：

- 输入：已经转好的 `txt`
- 中间：AI 自动生成分类体系，或使用种子分类体系
- 输出：按类别拆分好的 Markdown 文件

## 为什么这样做更高效

对这本书，最容易出错的不是“调用 AI”，而是前面的条目切分。

这份 `txt` 的正文有两个特点：

- 每条建议之间有稳定分隔符 `● • ————`
- 单条建议内部又被排版拆成了多行

所以推荐流程是：

1. 先把 500 条建议准确切出来。
2. 再让 AI 批量分类，而不是直接把整本书扔给 AI。
3. 最后导出成按类分组的 Markdown。

## 文件说明

- `kk_book_pipeline.py`
  - 主脚本
- `kk_taxonomy.seed.json`
  - 一份可直接使用的种子分类体系

## 推荐工作流

### 1. 提取 500 条建议

```powershell
python .\kk_book_pipeline.py extract `
  --input ".\宝贵的人生建议 (凯文·凯利) (z-library.sk, 1lib.sk, z-lib.sk).txt" `
  --output ".\data\raw_entries.jsonl" `
  --expected-count 500
```

输出文件：

- `data/raw_entries.jsonl`

每一行长这样：

```json
{
  "id": 1,
  "text": "对一个东西最好的批评是做出新东西来替代它。",
  "lines": ["对一个东西最好的批评", "是做出新东西来替代它。"]
}
```

### 2. 生成 AI 分类体系

先配置你的 API Key 和模型名：

```powershell
$env:OPENAI_API_KEY="你的密钥"
$env:OPENAI_MODEL="gpt-5.4"
$env:OPENAI_BASE_URL="https://api.openai.com/v1"
```

然后运行：

```powershell
python .\kk_book_pipeline.py build-taxonomy `
  --entries ".\data\raw_entries.jsonl" `
  --output ".\data\taxonomy.generated.json"
```

如果你不想让 AI 先生成分类体系，也可以直接跳过这一步，使用现成的：

- `kk_taxonomy.seed.json`

### 3. 批量分类

如果用 AI 生成的 taxonomy：

```powershell
python .\kk_book_pipeline.py classify `
  --entries ".\data\raw_entries.jsonl" `
  --taxonomy ".\data\taxonomy.generated.json" `
  --output ".\data\classified_entries.jsonl" `
  --batch-size 25
```

如果用种子 taxonomy：

```powershell
python .\kk_book_pipeline.py classify `
  --entries ".\data\raw_entries.jsonl" `
  --taxonomy ".\kk_taxonomy.seed.json" `
  --output ".\data\classified_entries.jsonl" `
  --batch-size 25
```

说明：

- `batch-size 25` 是一个比较稳的起点
- 分类结果会追加写入，所以中断后可以继续跑
- 如果模型偶尔不稳定，先把批次调小到 `15`

### 4. 导出 Markdown

```powershell
python .\kk_book_pipeline.py export-md `
  --classified ".\data\classified_entries.jsonl" `
  --output-dir ".\output"
```

输出目录大致会是：

```text
output/
  index.md
  review.md
  categories/
    01-自我认知.md
    02-成长学习.md
    03-行动执行.md
    ...
```

其中：

- `index.md`
  - 分类总索引
- `review.md`
  - 低置信度条目，方便人工复核
- `categories/*.md`
  - 按主类别拆分的 Markdown

## 最推荐的实际做法

对这本书，最稳的是“两阶段 AI”：

1. 先让 AI 看样本，产出一版分类体系。
2. 你快速看一遍 taxonomy，把不喜欢的类名改掉。
3. 再用固定 taxonomy 批量分类 500 条。

这样比“让 AI 一边想分类，一边实时打标签”稳定很多，后期也更容易复核。

## 你现在最该跑的命令

如果你想最快看到结果，按这个顺序跑：

```powershell
python .\kk_book_pipeline.py extract `
  --input ".\宝贵的人生建议 (凯文·凯利) (z-library.sk, 1lib.sk, z-lib.sk).txt" `
  --output ".\data\raw_entries.jsonl" `
  --expected-count 500

python .\kk_book_pipeline.py classify `
  --entries ".\data\raw_entries.jsonl" `
  --taxonomy ".\kk_taxonomy.seed.json" `
  --output ".\data\classified_entries.jsonl" `
  --batch-size 25

python .\kk_book_pipeline.py export-md `
  --classified ".\data\classified_entries.jsonl" `
  --output-dir ".\output"
```

如果你更在意分类体系的质量，就在 `extract` 后面先补跑一次 `build-taxonomy`。
