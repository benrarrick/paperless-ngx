from pydantic import BaseModel
from pydantic import Field


class DocumentClassifierSchema(BaseModel):
    title: str
    short_summary: str = Field(min_length=1, max_length=240)
    detailed_summary: str = Field(min_length=1, max_length=1800)
    tags: list[str]
    correspondents: list[str]
    document_types: list[str]
    storage_paths: list[str]
    dates: list[str]
