"""Search and read the admitted source corpus within a writing or fact-checking invocation."""

from podgen.writing.source_arguments import definitions

from ..source_handoff import attach_task_passages, resolve_review_reads
from .corpus import SourceCorpus

__all__ = ["SourceCorpus", "attach_task_passages", "definitions", "resolve_review_reads"]
