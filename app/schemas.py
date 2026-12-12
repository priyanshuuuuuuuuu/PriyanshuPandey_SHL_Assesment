"""Public API types are separate from the model's internal decisions."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1)

    @model_validator(mode="after")
    def last_message_is_user(self):
        if self.messages[-1].role != "user":
            raise ValueError("The last message must be from the user")
        return self


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    url: str
    test_type: str


class ChatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reply: str
    recommendations: list[Recommendation] = Field(default_factory=list, max_length=10)
    end_of_conversation: bool = False


class Plan(BaseModel):
    """Reconstructed each request: this is not stored conversation state."""

    model_config = ConfigDict(coerce_numbers_to_str=True)
    action: Literal["clarify", "recommend", "refine", "compare", "refuse", "confirm"]
    requirements: str = ""
    queries: list[str] = Field(default_factory=list, max_length=8)
    excluded: list[str] = Field(default_factory=list)
    previous_ids: list[str] = Field(default_factory=list)
    named_products: list[str] = Field(default_factory=list)
    clarification: str = ""
    primary_needs: list[str] = Field(default_factory=list)
    replace_previous: bool = False
    requested_count: int | None = Field(default=None, ge=1, le=10)

    @field_validator("queries", mode="before")
    @classmethod
    def bound_search_queries(cls, value):
        # A broad JD can elicit more queries than requested. Bound the work rather
        # than fail an otherwise usable conversation.
        return value[:8] if isinstance(value, list) else value


class Selection(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)
    reply: str = Field(min_length=1)
    assessment_ids: list[str] = Field(default_factory=list)
    end_of_conversation: bool = False
