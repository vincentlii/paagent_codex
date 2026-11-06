"""Resolve the one explicit bundled policy include; no arbitrary file expansion."""
from pathlib import Path

POLICY_INCLUDE = '<!-- product-policy: product_trading_policy.txt -->'
PERSONA = '提示词大纲_人设与思维方式.txt'
POLICY_FILE = 'product_trading_policy.txt'


def resolve_product_policy(prompt_dir: Path, module_id: str, text: str) -> str:
    if POLICY_INCLUDE not in text:
        return text  # Historical/custom packs retain their complete source.
    if module_id != PERSONA or text.count(POLICY_INCLUDE) != 1:
        raise ValueError('invalid_product_policy_include')
    policy = (Path(prompt_dir)/POLICY_FILE).read_text(encoding='utf-8')
    if not policy.strip() or POLICY_INCLUDE in policy:
        raise ValueError('invalid_product_policy_text')
    return text.replace(POLICY_INCLUDE, policy.rstrip('\n'))
