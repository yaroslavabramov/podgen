"""Operator-facing explanations of writing run failures."""


def recovery_hint(code):
    from podgen.retrieval.recovery import hint

    message = hint(code)
    if message is not None:
        return message
    return {
        "technical_recovery_limit_exhausted": "Две технические замены этой стадии уже использованы. Все ответы, обращения к источникам и неизвестный расход сохранены; новая генерация не отправлена.",
        "run_token_budget_exceeded": "Общий токенный лимит исчерпан до отправки. Для доказанного превышения общего input доступен resume --retry-total-input-budget UUID --max-total-input-tokens N. Остальные лимиты сохраняются.",
        "editorial_needs_material": "Отзыв сохранён; для правки требуются дополнительные источники. Генерация правки не отправлена.",
        "contradictory_editorial_decision": "Отзыв сохранён, но решение не согласуется с правками или вопросами. Требуется явное редакционное решение.",
    }.get(code)
