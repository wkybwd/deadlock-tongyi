#!/usr/bin/env python
"""生成 data/gamenames.json，供 /api/v1/gamenames 查询。

翻译时由桥直接在主词库匹配，导出的名称表与它共用别名消歧规则。

用法：
    python scripts/build_gamenames.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dlchat import paths                                  # noqa: E402
from dlchat.chat.glossary import name_aliases              # noqa: E402

CATEGORIES = ("hero", "item")   # 只保护英雄名和装备名；技能/状态里多是数值文本


def build_names(terms: dict[str, dict]) -> dict[str, str]:
    names = {en: v["zh"] for en, v in terms.items() if v.get("cat") in CATEGORIES}
    for alias, en in name_aliases(terms).items():
        if len(alias) > 1:
            names[alias] = names[en]
    return names


def main() -> int:
    glossary_path = paths.data_dir() / "glossary.json"
    if not glossary_path.exists():
        print(f"找不到 {glossary_path}，先跑 scripts/build_glossary.py")
        return 1
    data = json.loads(glossary_path.read_text(encoding="utf-8"))
    terms = data.get("terms", {})

    names = build_names(terms)

    out = paths.data_dir() / "gamenames.json"
    out.write_text(json.dumps(names, ensure_ascii=False, indent=1, sort_keys=True),
                   encoding="utf-8", newline="\n")
    print(f"已写入 {out}：{len(names)} 条（按分类 {CATEGORIES}）")
    for i, (en, zh) in enumerate(list(names.items())[:8]):
        print(f"  {en:<24} -> {zh}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
