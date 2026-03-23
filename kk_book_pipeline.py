#!/usr/bin/env python
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Sequence


SEPARATOR_RE = re.compile(r"^\s*●\s*•\s*[—\-]{4,}\s*$")
DATE_RE = re.compile(r"^\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?$")
ACK_RE = re.compile(r"^(致谢|Acknowledgements)\b", re.IGNORECASE)

DEFAULT_BOOK_TITLE = "宝贵的人生建议"
DEFAULT_ENCODING_CANDIDATES = ("utf-8-sig", "utf-8", "gb18030", "utf-16")

TAXONOMY_SYSTEM_PROMPT = """你是中文图书知识整理助手。
你的任务是为“格言/箴言/人生建议”类文本设计一个稳定、互斥优先、适合批量标注的分类体系。
输出必须是严格 JSON 对象，不要输出 Markdown，不要输出解释。"""

CLASSIFY_SYSTEM_PROMPT = """你是中文图书分类标注助手。
你需要严格依据给定 taxonomy 为每条建议选择 1 个主类别和 1 个子类别。
输出必须是严格 JSON 对象，不要输出 Markdown，不要输出解释。"""


@dataclass
class Entry:
    id: int
    text: str
    lines: List[str]

    def to_dict(self) -> Dict[str, object]:
        return {"id": self.id, "text": self.text, "lines": self.lines}


def read_text(path: Path) -> str:
    last_error = None
    for encoding in DEFAULT_ENCODING_CANDIDATES:
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
    raise RuntimeError(f"无法读取文件编码: {path}") from last_error


def normalize_lines(text: str) -> List[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", "")
    return text.split("\n")


def is_front_matter_marker(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if stripped in {"K.K.", "凯文·凯利", "致读者", "中文版序言"}:
        return True
    if DATE_RE.match(stripped):
        return True
    if "独家" in stripped and "建议" in stripped:
        return True
    if len(stripped) <= 20 and stripped.endswith("建议"):
        return True
    if len(stripped) <= 12 and stripped.endswith("序言"):
        return True
    return False


def find_first_separator(lines: Sequence[str]) -> int:
    for index, line in enumerate(lines):
        if SEPARATOR_RE.match(line):
            return index
    raise RuntimeError("没有在 TXT 中找到条目分隔符 `● • ————`。")


def auto_find_start_line(lines: Sequence[str]) -> int:
    first_separator = find_first_separator(lines)
    last_marker = None
    lookback_start = max(0, first_separator - 80)
    for index in range(lookback_start, first_separator):
        if is_front_matter_marker(lines[index]):
            last_marker = index
    if last_marker is None:
        return 0
    cursor = last_marker + 1
    while cursor < len(lines) and not lines[cursor].strip():
        cursor += 1
    return cursor


def find_line_after_marker(lines: Sequence[str], marker: str) -> int:
    for index, line in enumerate(lines):
        if marker in line:
            cursor = index + 1
            while cursor < len(lines) and not lines[cursor].strip():
                cursor += 1
            return cursor
    raise RuntimeError(f"未找到起始标记: {marker}")


def find_line_before_marker(lines: Sequence[str], marker: str) -> int:
    for index, line in enumerate(lines):
        if marker in line:
            return index
    return len(lines)


def strip_noise_edges(block_lines: List[str]) -> List[str]:
    lines = [line.strip() for line in block_lines if line.strip()]
    while lines and (is_front_matter_marker(lines[0]) or ACK_RE.match(lines[0])):
        lines.pop(0)
    while lines and (is_front_matter_marker(lines[-1]) or ACK_RE.match(lines[-1])):
        lines.pop()
    return lines


def needs_space(previous_char: str, next_char: str) -> bool:
    return (
        previous_char.isascii()
        and previous_char.isalnum()
        and next_char.isascii()
        and next_char.isalnum()
    )


def join_lines(lines: Sequence[str]) -> str:
    merged = ""
    for line in lines:
        if not merged:
            merged = line
            continue
        if needs_space(merged[-1], line[0]):
            merged += " " + line
        else:
            merged += line
    merged = re.sub(r"\s{2,}", " ", merged).strip()
    return merged


def extract_entries(
    text_path: Path,
    start_after: str | None = None,
    end_before: str | None = "致谢 Acknowledgements",
) -> List[Entry]:
    text = read_text(text_path)
    lines = normalize_lines(text)

    if start_after:
        start_line = find_line_after_marker(lines, start_after)
    else:
        start_line = auto_find_start_line(lines)

    end_line = find_line_before_marker(lines, end_before) if end_before else len(lines)
    blocks: List[List[str]] = []
    current: List[str] = []

    for raw_line in lines[start_line:end_line]:
        if SEPARATOR_RE.match(raw_line):
            cleaned_block = strip_noise_edges(current)
            if cleaned_block:
                blocks.append(cleaned_block)
            current = []
            continue
        current.append(raw_line)

    entries: List[Entry] = []
    for index, block in enumerate(blocks, start=1):
        text_value = join_lines(block)
        if not text_value:
            continue
        entries.append(Entry(id=index, text=text_value, lines=block))
    return entries


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def write_jsonl(path: Path, items: Iterable[Dict[str, object]]) -> None:
    ensure_parent(path)
    with path.open("w", encoding="utf-8") as handle:
        for item in items:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")


def load_jsonl(path: Path) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def select_evenly_spaced(entries: Sequence[Dict[str, object]], sample_size: int) -> List[Dict[str, object]]:
    if sample_size >= len(entries):
        return list(entries)
    step = (len(entries) - 1) / float(sample_size - 1)
    indexes = sorted({min(len(entries) - 1, int(round(i * step))) for i in range(sample_size)})
    return [entries[index] for index in indexes]


def extract_json_object(text: str) -> Dict[str, object]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def unquote_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def load_dotenv_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        os.environ[key] = unquote_env_value(value)


def load_dotenv() -> None:
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parent / ".env",
    ]
    seen = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        load_dotenv_file(resolved)


class OpenAICompatibleClient:
    def __init__(self, api_key: str, base_url: str, model: str, timeout: int = 180):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def chat(self, system_prompt: str, user_prompt: str, temperature: float = 0.2) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36",
        }

        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        last_error = None
        for attempt in range(1, 6):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = response.read().decode("utf-8")
                parsed = json.loads(body)
                return parsed["choices"][0]["message"]["content"]
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "ignore")
                last_error = RuntimeError(f"HTTP {exc.code}: {body[:500]}")
                if attempt == 5:
                    break
                time.sleep(min(20, 2 ** attempt))
            except (urllib.error.URLError, KeyError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt == 5:
                    break
                time.sleep(min(20, 2 ** attempt))
        raise RuntimeError("调用 AI 接口失败。") from last_error

    def chat_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.2) -> Dict[str, object]:
        content = self.chat(system_prompt=system_prompt, user_prompt=user_prompt, temperature=temperature)
        return extract_json_object(content)


def build_client_from_env() -> OpenAICompatibleClient:
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_MODEL")
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    if not api_key:
        raise RuntimeError("缺少环境变量 OPENAI_API_KEY")
    if not model:
        raise RuntimeError("缺少环境变量 OPENAI_MODEL")
    return OpenAICompatibleClient(api_key=api_key, base_url=base_url, model=model)


def format_sample_entries(entries: Sequence[Dict[str, object]]) -> str:
    return "\n".join(f"{item['id']:03d}. {item['text']}" for item in entries)


def summarize_taxonomy(taxonomy: Dict[str, object]) -> Dict[str, object]:
    categories = []
    for category in taxonomy.get("categories", []):
        categories.append(
            {
                "name": category["name"],
                "description": category.get("description", ""),
                "subcategories": [
                    {
                        "name": sub["name"],
                        "description": sub.get("description", ""),
                    }
                    for sub in category.get("subcategories", [])
                ],
            }
        )
    return {"categories": categories}


def build_taxonomy_maps(taxonomy: Dict[str, object]) -> tuple[Dict[str, set], Dict[str, str]]:
    allowed: Dict[str, set] = {}
    subcategory_to_category: Dict[str, str] = {}
    for category in taxonomy.get("categories", []):
        category_name = category["name"]
        allowed[category_name] = set()
        for subcategory in category.get("subcategories", []):
            subcategory_name = subcategory["name"]
            allowed[category_name].add(subcategory_name)
            subcategory_to_category.setdefault(subcategory_name, category_name)
    return allowed, subcategory_to_category


def normalize_classification_result(
    item: Dict[str, object],
    allowed: Dict[str, set],
    subcategory_to_category: Dict[str, str],
) -> Dict[str, object]:
    category = str(item["category"])
    subcategory = str(item["subcategory"])
    if category in allowed and subcategory in allowed[category]:
        return item
    inferred_category = subcategory_to_category.get(subcategory)
    if inferred_category:
        item["category"] = inferred_category
        return item
    raise RuntimeError(f"分类结果超出 taxonomy: {category} / {subcategory}")


def generate_taxonomy(
    entries_path: Path,
    output_path: Path,
    sample_size: int,
    book_title: str,
) -> None:
    entries = load_jsonl(entries_path)
    samples = select_evenly_spaced(entries, sample_size)
    client = build_client_from_env()

    user_prompt = f"""请为《{book_title}》设计一套适合批量整理的分类体系。

要求：
1. 顶级分类控制在 10 到 14 个。
2. 每个顶级分类下提供 2 到 6 个子分类。
3. 类别要尽量互斥，覆盖面要足够大。
4. 类别名称要适合最终输出为 Markdown 知识整理文件。
5. 额外提供 3 到 6 条分类规则，用于减少边界冲突。
6. 输出 JSON 对象，结构必须为：
{{
  "book_title": "...",
  "rules": ["..."],
  "categories": [
    {{
      "name": "...",
      "description": "...",
      "subcategories": [
        {{"name": "...", "description": "..."}}
      ]
    }}
  ]
}}

以下是抽样建议：
{format_sample_entries(samples)}
"""
    taxonomy = client.chat_json(
        system_prompt=TAXONOMY_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.3,
    )
    ensure_parent(output_path)
    output_path.write_text(json.dumps(taxonomy, ensure_ascii=False, indent=2), encoding="utf-8")


def batches(items: Sequence[Dict[str, object]], batch_size: int) -> Iterable[List[Dict[str, object]]]:
    for index in range(0, len(items), batch_size):
        yield list(items[index : index + batch_size])


def format_classification_batch(entries: Sequence[Dict[str, object]]) -> str:
    return "\n".join(f"{item['id']:03d}. {item['text']}" for item in entries)


def classify_batch(
    client: OpenAICompatibleClient,
    taxonomy: Dict[str, object],
    entries: Sequence[Dict[str, object]],
) -> List[Dict[str, object]]:
    prompt = f"""请根据给定 taxonomy 为以下建议分类。

分类规则：
1. 每条建议只选择 1 个主类别 category。
2. 子类别 subcategory 必须来自该主类别下。
3. tags 提供 2 到 4 个简短中文标签。
4. summary 用一句话概括建议重点，便于导出 Markdown 时浏览。
5. confidence 取 0 到 1 之间的小数。
6. 输出 JSON 对象，结构必须为：
{{
  "results": [
    {{
      "id": 1,
      "category": "...",
      "subcategory": "...",
      "tags": ["...", "..."],
      "summary": "...",
      "confidence": 0.82
    }}
  ]
}}

taxonomy:
{json.dumps(summarize_taxonomy(taxonomy), ensure_ascii=False, indent=2)}

待分类建议：
{format_classification_batch(entries)}
"""
    response = client.chat_json(
        system_prompt=CLASSIFY_SYSTEM_PROMPT,
        user_prompt=prompt,
        temperature=0.1,
    )
    results = response.get("results", [])
    if not isinstance(results, list):
        raise RuntimeError("分类结果格式错误：results 不是数组。")
    return results


def classify_entries(
    entries_path: Path,
    taxonomy_path: Path,
    output_path: Path,
    batch_size: int,
) -> None:
    entries = load_jsonl(entries_path)
    taxonomy = json.loads(taxonomy_path.read_text(encoding="utf-8"))
    allowed, subcategory_to_category = build_taxonomy_maps(taxonomy)
    client = build_client_from_env()

    completed: Dict[int, Dict[str, object]] = {}
    if output_path.exists():
        for row in load_jsonl(output_path):
            completed[int(row["id"])] = row

    pending = [entry for entry in entries if int(entry["id"]) not in completed]
    ensure_parent(output_path)

    with output_path.open("a", encoding="utf-8") as handle:
        for batch in batches(pending, batch_size):
            results = classify_batch(client=client, taxonomy=taxonomy, entries=batch)
            normalized_results = [
                normalize_classification_result(
                    item=item,
                    allowed=allowed,
                    subcategory_to_category=subcategory_to_category,
                )
                for item in results
            ]
            by_id = {int(item["id"]): item for item in normalized_results}
            for entry in batch:
                entry_id = int(entry["id"])
                if entry_id not in by_id:
                    raise RuntimeError(f"AI 返回结果缺少条目 {entry_id}")
                merged = {
                    "id": entry_id,
                    "text": entry["text"],
                    "lines": entry.get("lines", []),
                    "category": by_id[entry_id]["category"],
                    "subcategory": by_id[entry_id]["subcategory"],
                    "tags": by_id[entry_id].get("tags", []),
                    "summary": by_id[entry_id].get("summary", ""),
                    "confidence": by_id[entry_id].get("confidence", 0),
                }
                handle.write(json.dumps(merged, ensure_ascii=False) + "\n")
            handle.flush()
            print(f"已完成 {min(entry['id'] for entry in batch):03d}-{max(entry['id'] for entry in batch):03d}")


def safe_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "-", name).strip()
    name = re.sub(r"\s+", "-", name)
    return name or "untitled"


def group_by_category(rows: Sequence[Dict[str, object]]) -> List[Dict[str, object]]:
    grouped: Dict[str, Dict[str, List[Dict[str, object]]]] = {}
    for row in rows:
        category = str(row["category"])
        subcategory = str(row["subcategory"])
        grouped.setdefault(category, {}).setdefault(subcategory, []).append(row)

    output = []
    for category in sorted(grouped.keys()):
        subgroups = []
        for subcategory in sorted(grouped[category].keys()):
            items = sorted(grouped[category][subcategory], key=lambda item: int(item["id"]))
            subgroups.append({"subcategory": subcategory, "items": items})
        output.append({"category": category, "subgroups": subgroups})
    return output


def export_markdown(
    classified_path: Path,
    output_dir: Path,
    book_title: str,
    review_threshold: float,
) -> None:
    rows = load_jsonl(classified_path)
    grouped = group_by_category(rows)
    categories_dir = output_dir / "categories"
    categories_dir.mkdir(parents=True, exist_ok=True)
    for stale_file in categories_dir.glob("*.md"):
        stale_file.unlink()
    notion_dir = output_dir / "notion"
    notion_dir.mkdir(parents=True, exist_ok=True)

    index_lines = [
        f"# {book_title} 分类索引",
        "",
        f"- 总条目数：{len(rows)}",
        f"- 分类文件数：{len(grouped)}",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## 分类目录",
        "",
    ]

    for index, group in enumerate(grouped, start=1):
        category_name = group["category"]
        count = sum(len(subgroup["items"]) for subgroup in group["subgroups"])
        filename = f"{safe_filename(category_name)}.md"
        category_path = categories_dir / filename

        index_lines.append(f"- [{category_name}](categories/{filename}) ({count})")

        lines = [f"# {category_name}", ""]
        for subgroup in group["subgroups"]:
            lines.append(f"## {subgroup['subcategory']}")
            lines.append("")
            for item in subgroup["items"]:
                lines.append(item["text"])
                lines.append("")
                lines.append(f"- 标签：{', '.join(item.get('tags', [])) or '无'}")
                lines.append(f"- 摘要：{item.get('summary', '').strip() or '无'}")
                lines.append("")
                lines.append("---")
                lines.append("")
        category_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")

    (output_dir / "index.md").write_text("\n".join(index_lines).strip() + "\n", encoding="utf-8")

    low_confidence = [
        row for row in sorted(rows, key=lambda item: float(item.get("confidence", 0)))
        if float(row.get("confidence", 0)) < review_threshold
    ]
    review_lines = [
        f"# {book_title} 低置信度复核清单",
        "",
        f"- 阈值：{review_threshold:.2f}",
        f"- 条目数：{len(low_confidence)}",
        "",
    ]
    for row in low_confidence:
        review_lines.append(row["text"])
        review_lines.append("")
        review_lines.append(f"- 当前分类：{row['category']} / {row['subcategory']}")
        review_lines.append(f"- 标签：{', '.join(row.get('tags', [])) or '无'}")
        review_lines.append(f"- 摘要：{row.get('summary', '').strip() or '无'}")
        review_lines.append("")
        review_lines.append("---")
        review_lines.append("")
    (output_dir / "review.md").write_text("\n".join(review_lines).strip() + "\n", encoding="utf-8")

    combined_lines = [
        f"# {book_title} 分类合集",
        "",
        "这份文件适合直接导入或粘贴到 Notion 的单个页面中。",
        "",
    ]
    for group in grouped:
        combined_lines.append(f"## {group['category']}")
        combined_lines.append("")
        for subgroup in group["subgroups"]:
            combined_lines.append(f"### {subgroup['subcategory']}")
            combined_lines.append("")
            for item in subgroup["items"]:
                combined_lines.append(item["text"])
                combined_lines.append("")
                combined_lines.append(f"- 标签：{', '.join(item.get('tags', [])) or '无'}")
                combined_lines.append(f"- 摘要：{item.get('summary', '').strip() or '无'}")
                combined_lines.append("")
                combined_lines.append("---")
                combined_lines.append("")
    (notion_dir / "分类合集.md").write_text("\n".join(combined_lines).strip() + "\n", encoding="utf-8")

    overview_lines = [
        f"# {book_title} Notion 管理页",
        "",
        "推荐用法：在这个总页面下面放一个数据库，而不是把 500 条建议全部塞进一个超长页面。",
        "",
        "## 推荐结构",
        "",
        "- 一个总页面：用于说明、导航和放置数据库视图",
        "- 一个数据库：每条建议一行，便于筛选、搜索、排序",
        "- 可选的分类子页面：用于阅读整理后的分类内容",
        "",
        "## 分类统计",
        "",
    ]
    for group in grouped:
        count = sum(len(subgroup["items"]) for subgroup in group["subgroups"])
        overview_lines.append(f"- {group['category']}：{count}")
    (notion_dir / "Notion管理页.md").write_text("\n".join(overview_lines).strip() + "\n", encoding="utf-8")

    csv_path = notion_dir / "分类数据库.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["原文", "主分类", "子分类", "标签", "摘要", "原编号"],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "原文": row["text"],
                    "主分类": row["category"],
                    "子分类": row["subcategory"],
                    "标签": ", ".join(row.get("tags", [])),
                    "摘要": row.get("summary", "").strip(),
                    "原编号": row["id"],
                }
            )


def cmd_extract(args: argparse.Namespace) -> None:
    entries = extract_entries(
        text_path=Path(args.input),
        start_after=args.start_after,
        end_before=args.end_before,
    )
    if args.expected_count and len(entries) != args.expected_count:
        raise RuntimeError(f"提取条目数为 {len(entries)}，与预期 {args.expected_count} 不一致。")
    write_jsonl(Path(args.output), (entry.to_dict() for entry in entries))
    print(f"已提取 {len(entries)} 条建议 -> {args.output}")


def cmd_build_taxonomy(args: argparse.Namespace) -> None:
    generate_taxonomy(
        entries_path=Path(args.entries),
        output_path=Path(args.output),
        sample_size=args.sample_size,
        book_title=args.book_title,
    )
    print(f"已生成 taxonomy -> {args.output}")


def cmd_classify(args: argparse.Namespace) -> None:
    classify_entries(
        entries_path=Path(args.entries),
        taxonomy_path=Path(args.taxonomy),
        output_path=Path(args.output),
        batch_size=args.batch_size,
    )
    print(f"已完成分类 -> {args.output}")


def cmd_export_md(args: argparse.Namespace) -> None:
    export_markdown(
        classified_path=Path(args.classified),
        output_dir=Path(args.output_dir),
        book_title=args.book_title,
        review_threshold=args.review_threshold,
    )
    print(f"已导出 Markdown -> {args.output_dir}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="将《宝贵的人生建议》TXT 整理为 AI 分类后的 Markdown。")
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract_parser = subparsers.add_parser("extract", help="从 TXT 提取建议条目")
    extract_parser.add_argument("--input", required=True, help="TXT 文件路径")
    extract_parser.add_argument("--output", required=True, help="输出 JSONL 路径")
    extract_parser.add_argument("--start-after", help="从包含该文本的下一行开始提取")
    extract_parser.add_argument("--end-before", default="致谢 Acknowledgements", help="在包含该文本的行之前结束")
    extract_parser.add_argument("--expected-count", type=int, default=0, help="预期条目数，用于校验")
    extract_parser.set_defaults(func=cmd_extract)

    taxonomy_parser = subparsers.add_parser("build-taxonomy", help="基于样本建议生成分类体系")
    taxonomy_parser.add_argument("--entries", required=True, help="提取后的 JSONL 路径")
    taxonomy_parser.add_argument("--output", required=True, help="taxonomy 输出路径")
    taxonomy_parser.add_argument("--sample-size", type=int, default=120, help="抽样数量")
    taxonomy_parser.add_argument("--book-title", default=DEFAULT_BOOK_TITLE, help="书名")
    taxonomy_parser.set_defaults(func=cmd_build_taxonomy)

    classify_parser = subparsers.add_parser("classify", help="调用 AI 批量分类")
    classify_parser.add_argument("--entries", required=True, help="提取后的 JSONL 路径")
    classify_parser.add_argument("--taxonomy", required=True, help="taxonomy JSON 路径")
    classify_parser.add_argument("--output", required=True, help="分类结果 JSONL 路径")
    classify_parser.add_argument("--batch-size", type=int, default=25, help="每批次发送给 AI 的条目数")
    classify_parser.set_defaults(func=cmd_classify)

    export_parser = subparsers.add_parser("export-md", help="导出 Markdown 文件")
    export_parser.add_argument("--classified", required=True, help="分类结果 JSONL 路径")
    export_parser.add_argument("--output-dir", required=True, help="Markdown 输出目录")
    export_parser.add_argument("--book-title", default=DEFAULT_BOOK_TITLE, help="书名")
    export_parser.add_argument("--review-threshold", type=float, default=0.72, help="低置信度复核阈值")
    export_parser.set_defaults(func=cmd_export_md)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
