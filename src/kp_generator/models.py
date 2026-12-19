"""Pydantic models for clients and generated proposal content."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, WithJsonSchema

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# Keep Decimal in Python, but expose a plain number in the OpenAI JSON schema.
Money = Annotated[
    Decimal,
    Field(ge=0),
    WithJsonSchema({"type": "number", "minimum": 0}),
]


class Client(BaseModel):
    """A client row loaded from a CSV or XLSX file."""

    company_name: NonEmptyStr
    contact_person: NonEmptyStr
    needs: NonEmptyStr
    budget: Decimal = Field(gt=0)
    row_number: int | None = None


class WorkStage(BaseModel):
    """One stage of work in a commercial proposal."""

    name: NonEmptyStr = Field(description="Название этапа работ")
    description: NonEmptyStr = Field(description="Краткое описание этапа")
    duration: NonEmptyStr = Field(description='Срок выполнения этапа, например "2 недели"')
    price: Money = Field(description="Стоимость этапа в рублях")


class ProposalContent(BaseModel):
    """Structured commercial proposal generated for a client."""

    title: NonEmptyStr = Field(description="Заголовок коммерческого предложения")
    greeting: NonEmptyStr = Field(description="Персональное приветствие контактного лица")
    problem_summary: NonEmptyStr = Field(
        description="Краткое описание потребностей и проблем клиента"
    )
    solution: NonEmptyStr = Field(description="Предлагаемое решение под задачи клиента")
    stages: list[WorkStage] = Field(
        min_length=3,
        max_length=4,
        description="Этапы работ: от 3 до 4 шагов со сроками и ценами",
    )
    total_cost: Money = Field(description="Итоговая стоимость предложения в рублях")
    benefits: list[NonEmptyStr] = Field(
        min_length=1,
        description="Ключевые преимущества предложения для клиента",
    )
    call_to_action: NonEmptyStr = Field(description="Призыв к действию и следующий шаг для клиента")

    def stages_total(self) -> Decimal:
        """Return the sum of all stage prices."""
        return sum((stage.price for stage in self.stages), start=Decimal("0"))
