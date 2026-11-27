"""Identify questions that request a comparison, calculation, or multiple conditions."""

import re

_MULTIPLE_REQUESTS = re.compile(
    r"각각|둘\s*(?:다|중)|두\s*(?:모델|제품|조건|기능|요구)|(?:비교|차이|합계|몇\s*배|최소\s*몇)"
    r"|[?？]\s*[^?？\s]|(?:이며|하며|되며|이고|하고|있고|없고|려면|는데)\s*,\s*\S"
    r"|(?:무엇|얼마|어떤|어떻게|몇).{0,60}?(?:이며|이고|으며|하고|하며|되고|있고)\s+"
    r"|\b(?:compare|respectively|whereas|both|how many more)\b",
    re.IGNORECASE,
)


def has_multiple_requirements(question: str, models: list[str]) -> bool:
    return len(set(models)) > 1 or bool(
        _MULTIPLE_REQUESTS.search(" ".join(question.split()))
    )
