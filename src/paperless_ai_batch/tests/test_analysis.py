from unittest.mock import MagicMock

import pytest

from documents.models import Correspondent
from documents.models import Document
from documents.models import Tag
from paperless_ai_batch.analysis import _build_synthesis_prompt


@pytest.fixture
def mock_document():
    doc = MagicMock(spec=Document)
    doc.filename = "test_file.pdf"
    return doc


@pytest.mark.django_db
def test_synthesis_prompt_includes_existing_taxonomy(mock_document):
    Tag.objects.create(name="Taxes")
    Correspondent.objects.create(name="IRS")

    prompt = _build_synthesis_prompt(mock_document, chunk_results=[])

    assert "Existing tags: Taxes" in prompt
    assert "Existing correspondents: IRS" in prompt
    assert "at most 1-2 new ones in total" in prompt


@pytest.mark.django_db
def test_synthesis_prompt_omits_taxonomy_section_when_archive_empty(mock_document):
    prompt = _build_synthesis_prompt(mock_document, chunk_results=[])

    assert "Existing values already used in this archive" not in prompt
