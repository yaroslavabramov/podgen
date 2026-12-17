"""Retry a provider credit refusal on explicit request."""

from .contracts import RunFailure
from .retry import failed_request, prepare_retry


def authorize_credit_retry(journal, run_id, target_id, *, guard, allow_create=True):
    stages = journal.manifest(run_id)["stages"]
    groups = journal.attempts_many(run_id, stages)
    for rows in groups.values():
        target = next((row for row in rows if row["invocation_id"] == target_id), None)
        if target:
            break
    else:
        raise RunFailure("credit_refusal_retry_not_eligible", run_id=run_id)

    for child in rows:
        if child["attempt_kind"] == "credit_retry" and child["parent_invocation_id"] == target_id:
            return child
    if target["status"] in ("submitting", "waiting", "outcome_unknown"):
        raise RunFailure("credit_refusal_retry_outcome_unknown", run_id=run_id, invocation_id=target_id)
    if target["status"] != "failed":
        raise RunFailure("credit_refusal_retry_not_eligible", run_id=run_id, invocation_id=target_id)
    request = failed_request(journal, target)
    if request.get("failure_code") != "credit_refusal":
        raise RunFailure("credit_refusal_retry_not_eligible", run_id=run_id, invocation_id=target_id)
    if not allow_create or rows[-1] != target:
        raise RunFailure("credit_refusal_retry_not_current", run_id=run_id, invocation_id=target_id)
    guard()
    return prepare_retry(journal, target, request, "credit_retry")


def recovery_hint(code):
    from podgen.retrieval.recovery import hint

    message = hint(code)
    if message is not None:
        return message
    return {
        "technical_recovery_limit_exhausted": "Две технические замены этой стадии уже использованы. Все ответы, обращения к источникам и неизвестный расход сохранены; новая генерация не отправлена.",
        "run_token_budget_exceeded": "Общий токенный лимит исчерпан до отправки. Для доказанного превышения общего input доступен resume --retry-total-input-budget UUID --max-total-input-tokens N. Остальные лимиты сохраняются.",
        "legacy_outbound_disabled_start_compact_run": "Старый полный запрос сохранён для просмотра. Сетевое продолжение отключено: создайте новый запуск с editorial-role-packets/1 и новым run-id.",
        "role_visible_byte_budget_exceeded": "Запрос сохранён и генерация не отправлена. Для этого UUID доступен resume --retry-input-budget UUID --max-visible-bytes 262144 --max-input-tokens 65536; реальные токены, контекст модели и общий бюджет проверяются заново.",
        "role_input_token_budget_exceeded": "Подсчёт превысил местный токенный порог; генерация не отправлена. Адресное продолжение: resume --retry-input-budget UUID --max-input-tokens 65536. Контекст модели и общий бюджет остаются обязательными.",
        "editorial_needs_material": "Отзыв сохранён; для правки требуются дополнительные источники. Генерация правки не отправлена.",
        "contradictory_editorial_decision": "Отзыв сохранён, но решение не согласуется с правками или вопросами. Требуется явное редакционное решение.",
        "plan_target_repair_not_eligible": "Исправление адресов допустимо только для сохранённого plan-review с невалидными указателями и неизменённым планом; суждения и решение не переписываются.",
        "plan_target_repair_action_used": "Отдельная попытка исправления адресов уже использована; нового исправления не создано. Подтверждённый отказ по балансу возобновляется отдельно через --retry-credit-refusal.",
        "plan_target_repair_already_used": "Для этой версии plan-review попытка исправления адресов уже использована.",
        "plan_target_repair_not_current": "Указанная попытка plan-review уже не текущая.",
        "credit_refusal_retry_not_eligible": "Повтор разрешён только для архивного отказа submit: HTTP 429, credit_balance_exhausted, без response ID и неоднозначности. Успешные ответы и другие ошибки не повторяются.",
        "credit_refusal_retry_outcome_unknown": "Исход запроса неизвестен либо уже имеется незавершённый ответ провайдера. Повторная генерация запрещена; требуется сверка сохранённого ответа/состояния у провайдера.",
        "credit_refusal_retry_not_current": "Указанная попытка уже не текущая. Используйте UUID конкретной последней отказавшей попытки.",
        "credit_refusal_retry_action_used": "Это действие уже использовано. Нового повтора не создано. Для нового подтверждённого отказа по балансу явно укажите UUID новой отказавшей попытки.",
    }.get(code)
