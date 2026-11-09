"""Export the actual bundled role knowledge inventory without model calls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from pa_agent.agent_runtime.knowledge_bundle import build_knowledge_bundle
from pa_agent.ai.prompt_assembler import stage1_prompt_txt_files, stage2_prompt_txt_files
from pa_agent.config.paths import PROMPT_DIR


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt-dir", type=Path, default=PROMPT_DIR)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    inventories = {}
    for name, role, joint, knowledge_ids in (
        ("stage1", "stage1", False, stage1_prompt_txt_files()),
        ("pa_stage2", "stage2", False, stage2_prompt_txt_files(load_full_strategy_library=True)),
        ("joint_stage2", "stage2", True, stage2_prompt_txt_files(load_full_strategy_library=True)),
    ):
        modules, manifest = build_knowledge_bundle(
            prompt_dir=args.prompt_dir,
            knowledge_ids=knowledge_ids,
            role=role,
            joint_stage2=joint,
        )
        inventories[name] = {
            "selection": "stage1_baseline" if role == "stage1" else "full_library_audit",
            "manifest": manifest,
            "section_ids": {
                module_id: [section["section_id"] for section in module["sections"]]
                for module_id, module in modules.items()
            },
        }
    payload = {"protocol": "pa_role_knowledge_inventory_v1", "roles": inventories}
    output = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
