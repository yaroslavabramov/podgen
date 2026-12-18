"""A labelled fictional scene: no paid research and no invented documentary claims."""

from hashlib import sha256

from podgen.persistence.editorial_documents import import_document
from podgen.runtime.editorial.editorial_inputs import import_shared

VERSION = "audition-story/1"
# This date is part of the recorded audition input, independent of the current episode clock.
CUTOFF = "2026-12-02"
TITLE = "Последний поезд"
TEXT = "Это вымышленная история для пробы ведущих. Друзья Лена и Саша собирались на последний поезд. Лена предложила выехать на вокзал заранее. Саша решил сначала зайти в кафе: до поезда оставалось сорок минут. Заказ задержался, а на дороге оказалась пробка. На платформу они пришли через две минуты после отправления. Пришлось остаться в городе до утра. На следующую поездку они договорились закладывать время на непредвиденные задержки. Саша взял приготовленный дома кофе, и на вокзал они приехали заранее."


PATH = "audition/story.txt"


def packet(production):
    from podgen.episodes.production.topic import assignment

    a = assignment(production).model_dump(mode="json", exclude={"duration_estimate"})
    a["style_guidance"] = ["Это проба ведущих по вымышленной истории, а не документальный выпуск."]
    return dict(
        contract="editorial-input/1",
        assignment=a,
        documents=[
            dict(
                key="story",
                title=TITLE,
                source_path=PATH,
                sha256=sha256(TEXT.encode()).hexdigest(),
                purpose="primary",
            )
        ],
        dossier=dict(
            summary=TEXT,
            summary_support_labels=["K1"],
            throughline_constraints=["История вымышленная. Сохранить её события и последовательность."],
            threads=[],
            knowledge_cards=[
                dict(
                    label="K1",
                    title=TITLE,
                    claim=TEXT,
                    context="Учебная вымышленная история для сравнения настроек ведущих.",
                    limitations=["Никаких утверждений о реальных людях и событиях."],
                    excerpts=[dict(text=TEXT, document="story", start=0, end=len(TEXT))],
                )
            ],
        ),
    )


def admit(repo, project, production):
    scope = f"audition:{production.run_id}"
    ref = import_document(repo, project, TEXT.encode(), source_path=PATH, purpose="primary", scope_key=scope)
    return import_shared(repo, project, packet(production), {PATH: ref.model_dump(mode="json")})
