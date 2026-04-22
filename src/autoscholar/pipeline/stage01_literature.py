"""
阶段1：文献调研 (01_literature)

输入：
  - project.yaml 中的 topic（研究问题）
  - [可选] 01_literature/input/ 下的 PDF 论文
  - [可选] 网络检索（Semantic Scholar / arxiv）

输出：
  - 01_literature/search_results/        原始检索结果 JSON
  - 01_literature/analysis_report.md     综合分析报告（供用户审阅）

state.json 新增字段：
  - papers_found: int        检索到的论文总数
  - papers_analyzed: int     成功分析的论文数
  - search_queries: list     使用的检索词
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..config import AutoScholarConfig
from ..shared import ensure_dir, read_text, utc_now, write_text
from ..state import ProjectSession, StageState
from .base import StageAgent, StageResult


class LiteratureAgent(StageAgent):
    stage_id = "01_literature"
    stage_key = "literature"
    system_prompt_name = "stage01_literature"

    def run(self, session: ProjectSession, *, stream: bool = True) -> StageResult:
        """
        执行文献调研阶段。

        流程：
        1. 从 project.yaml 读取研究问题
        2. 检查 input/ 目录是否有本地 PDF
        3. 执行网络检索（如果启用）
        4. 逐篇解析论文（提取 Method/Result/Gap/Contribution）
        5. 整合分析，生成 analysis_report.md
        """
        state = session.stage(self.stage_id)
        sdir = self.stage_dir(session)
        topic = session.topic

        run = state.start_run(self.model)

        try:
            # ── Step 1: 收集论文 ──────────────────────────────────────────────
            papers: list[dict[str, Any]] = []

            # 1a. 本地 PDF
            local_papers = self._collect_local_pdfs(sdir / "input")
            papers.extend(local_papers)

            # 1b. 网络检索
            if self.config.literature.semantic_scholar_enabled:
                ss_papers = self._search_semantic_scholar(topic)
                papers.extend(ss_papers)

            if self.config.literature.arxiv_enabled:
                arxiv_papers = self._search_arxiv(topic)
                papers.extend(arxiv_papers)

            # 去重（按 title）
            seen_titles: set[str] = set()
            unique_papers = []
            for p in papers:
                t = p.get("title", "").lower().strip()
                if t and t not in seen_titles:
                    seen_titles.add(t)
                    unique_papers.append(p)
            papers = unique_papers

            # 保存原始检索结果
            results_dir = ensure_dir(sdir / "search_results")
            (results_dir / "papers_raw.json").write_text(
                json.dumps(papers, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            # ── Step 2: AI 深度分析 ───────────────────────────────────────────
            system = self.load_system_prompt()
            papers_summary = self._format_papers_for_prompt(papers)

            messages = [
                {
                    "role": "user",
                    "content": (
                        f"## 研究问题\n{topic}\n\n"
                        f"## 检索到的论文（共 {len(papers)} 篇）\n\n"
                        f"{papers_summary}\n\n"
                        "请按照系统提示词的要求，生成完整的文献分析报告。"
                        "报告需包含：研究背景、核心方法综述、关键发现、研究空白、"
                        "对本研究的启示，以及 Related Work 草稿。"
                    ),
                }
            ]

            print("\n[阶段1] 正在让 Claude 深度分析文献...\n")
            report_text, tokens = self.call_claude(
                messages, system=system, max_tokens=8192, stream=stream
            )

            # ── Step 3: 保存输出 ──────────────────────────────────────────────
            out_path = self.write_output(session, state, "01_result.md", report_text, "report")

            # 更新 state 统计
            state._meta = getattr(state, "_meta", {})
            state.next_action = (
                "请审阅 01_literature/01_result.md，"
                "确认无误后运行阶段2（实验设计）。"
            )
            state.finish_run(run, tokens_used=tokens)

            return StageResult(
                ok=True,
                output_files={"report": out_path},
                summary=(
                    f"文献调研完成。共分析 {len(papers)} 篇论文，"
                    f"分析报告已保存至 01_literature/01_result.md。"
                    f"请审阅报告，确认研究背景和 Gap 分析是否准确。"
                ),
                tokens_used=tokens,
            )

        except Exception as e:
            state.finish_run(run, error=str(e))
            return StageResult(ok=False, output_files={}, summary="", error=str(e))

    # ── 私有方法 ──────────────────────────────────────────────────────────────

    def _collect_local_pdfs(self, input_dir: Path) -> list[dict[str, Any]]:
        """解析本地 PDF 文件，提取文本。"""
        if not input_dir.exists():
            return []
        papers = []
        pdf_files = list(input_dir.glob("*.pdf"))
        if not pdf_files:
            return []

        print(f"[阶段1] 发现本地 PDF：{len(pdf_files)} 篇，正在解析...")
        for pdf_path in pdf_files:
            try:
                text = self._extract_pdf_text(pdf_path)
                # 截断到 max_tokens_per_paper 估算的字符数（约 4 chars/token）
                max_chars = self.config.literature.max_tokens_per_paper * 4
                papers.append({
                    "source": "local_pdf",
                    "title": pdf_path.stem,
                    "path": str(pdf_path),
                    "text": text[:max_chars],
                    "abstract": text[:2000],
                })
            except Exception as e:
                print(f"  警告：无法解析 {pdf_path.name}：{e}")
        return papers

    def _extract_pdf_text(self, pdf_path: Path) -> str:
        """使用 pymupdf 提取 PDF 文本。"""
        try:
            import fitz  # pymupdf
            doc = fitz.open(str(pdf_path))
            text = ""
            for page in doc:
                text += page.get_text()
            return text
        except ImportError:
            return f"[PDF 解析失败：请安装 pymupdf: pip install pymupdf]\n文件：{pdf_path.name}"

    def _search_semantic_scholar(self, topic: str) -> list[dict[str, Any]]:
        """调用 Semantic Scholar API 检索论文。"""
        try:
            import httpx
        except ImportError:
            print("  警告：httpx 未安装，跳过 Semantic Scholar 检索")
            return []

        print(f"[阶段1] 检索 Semantic Scholar：{topic[:50]}...")
        base_url = "https://api.semanticscholar.org/graph/v1/paper/search"
        params = {
            "query": topic,
            "limit": self.config.literature.semantic_scholar_max_results,
            "fields": "title,abstract,year,authors,citationCount,url,venue",
        }
        headers = {}
        if self.config.literature.semantic_scholar_api_key:
            headers["x-api-key"] = self.config.literature.semantic_scholar_api_key

        try:
            resp = httpx.get(base_url, params=params, headers=headers, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            papers = []
            for item in data.get("data", []):
                papers.append({
                    "source": "semantic_scholar",
                    "title": item.get("title", ""),
                    "abstract": item.get("abstract", ""),
                    "year": item.get("year"),
                    "authors": [a.get("name", "") for a in item.get("authors", [])],
                    "citations": item.get("citationCount", 0),
                    "url": item.get("url", ""),
                    "venue": item.get("venue", ""),
                })
            print(f"  Semantic Scholar 返回 {len(papers)} 篇")
            return papers
        except Exception as e:
            print(f"  警告：Semantic Scholar 检索失败：{e}")
            return []

    def _search_arxiv(self, topic: str) -> list[dict[str, Any]]:
        """调用 arxiv API 检索论文。"""
        try:
            import httpx
        except ImportError:
            return []

        print(f"[阶段1] 检索 arxiv：{topic[:50]}...")
        import urllib.parse

        query = urllib.parse.quote(topic)
        url = (
            f"http://export.arxiv.org/api/query?"
            f"search_query=all:{query}"
            f"&max_results={self.config.literature.arxiv_max_results}"
            f"&sortBy=relevance&sortOrder=descending"
        )

        try:
            resp = httpx.get(url, timeout=30)
            resp.raise_for_status()
            # 简单解析 Atom XML
            import xml.etree.ElementTree as ET
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            root = ET.fromstring(resp.text)
            papers = []
            for entry in root.findall("atom:entry", ns):
                title = (entry.findtext("atom:title", "", ns) or "").strip()
                abstract = (entry.findtext("atom:summary", "", ns) or "").strip()
                link_el = entry.find("atom:id", ns)
                link = link_el.text.strip() if link_el is not None else ""
                papers.append({
                    "source": "arxiv",
                    "title": title,
                    "abstract": abstract,
                    "url": link,
                    "text": abstract,
                })
            print(f"  arxiv 返回 {len(papers)} 篇")
            return papers
        except Exception as e:
            print(f"  警告：arxiv 检索失败：{e}")
            return []

    def _format_papers_for_prompt(self, papers: list[dict[str, Any]]) -> str:
        """将论文列表格式化为 prompt 友好的文本。"""
        lines = []
        for i, p in enumerate(papers, 1):
            title = p.get("title", "Unknown")
            source = p.get("source", "")
            abstract = p.get("abstract", p.get("text", ""))[:800]
            year = p.get("year", "")
            venue = p.get("venue", "")
            citations = p.get("citations", "")

            line = f"### [{i}] {title}"
            if year:
                line += f" ({year})"
            if venue:
                line += f" — {venue}"
            if citations:
                line += f" [引用: {citations}]"
            lines.append(line)
            lines.append(f"来源: {source}")
            if abstract:
                lines.append(f"摘要: {abstract}")
            lines.append("")
        return "\n".join(lines)
