"""Map a purely negative finding to an abstention, never a cited answer.

Run *after* the semantic verifier. Keep ordinary factual negations (for example
'不依赖 GPU') and partially supported multi-claim answers distinct.
"""

import re

ABSENT = re.compile(
    r"(?:未(?:能)?(?:明确|具体|直接)?(?:提供|给出|说明|提及|查到|找到|包含|涉及|列出|记录|见(?=相关|提及|记载|对应|描述|说明|报告)|披露|标明|报告)"
    r"|没(?:有)?(?:提供|给出|找到|提及|包含|说明|列出|记录|相关)"
    r"|(?:证据|信息|资料)不足|找不到|无法(?:确定|得知|回答|确认|推断|判断|给出|获知)"
    r"|(?:not|never)\s+(?:provided|specified|mentioned|reported|available|given|stated)"
    r"|(?:not|never)\s+(?:provide|specify|mention|report|contain|include|state)"
    r"|insufficient (?:information|evidence)|no (?:data|evidence|information))",
    re.I,
)


def no_answer(lines):
    return bool(lines) and all(ABSENT.search(line) for line in lines)
