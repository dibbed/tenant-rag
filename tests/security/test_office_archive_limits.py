import zipfile

import pytest

from ragbot.configs.settings import settings
from ragbot.rag.exceptions import DocumentProcessingError
from ragbot.rag.loaders.docx import DOCXLoader


@pytest.mark.asyncio
async def test_docx_expansion_limit_is_not_swallowed(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.docx"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"x" * (1024 * 1024 + 1))
    monkeypatch.setattr(settings.multi_format, "docx_max_uncompressed_mb", 1)
    with pytest.raises(DocumentProcessingError, match="uncompressed size"):
        await DOCXLoader().load(str(path))
