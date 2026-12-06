"""文档索引必须点到仓库里每一份 Markdown（索引自己除外）。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "docs" / "README.md"


def test_docs_index_links_every_markdown():
    text = INDEX.read_text(encoding="utf-8")
    missing = []
    candidates = [ROOT / "README.md", ROOT / "CLAUDE.md"]
    candidates.extend((ROOT / "docs").rglob("*.md"))
    candidates.extend((ROOT / "agent_skills").rglob("*.md"))
    for path in candidates:
        if not path.is_file() or path.resolve() == INDEX.resolve():
            continue
        rel = path.relative_to(ROOT).as_posix()
        # 索引放在 docs/ 下，链接相对该目录
        if rel.startswith("docs/"):
            target = rel[len("docs/"):]
        else:
            target = "../" + rel
        if target not in text:
            missing.append(target)
    assert missing == []
