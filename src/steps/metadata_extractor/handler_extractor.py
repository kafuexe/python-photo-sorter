import logging
from pathlib import Path

from ...handlers.empty_date import is_empty_date
from ...handlers.registry import HandlerRegistry
from .base import BaseMetadataExtractor

logger = logging.getLogger(__name__)


class MetadataExtractor(BaseMetadataExtractor):
    def __init__(self, registry: HandlerRegistry):
        self._registry = registry

    def extract(self, file_path: Path) -> dict:
        """Run the applicable handlers in priority order until one finds a date.
        Other keys accumulate until then."""
        extension = file_path.suffix.lower().lstrip(".")
        handlers = self._registry.get_handlers(extension)

        merged: dict = {}
        for handler in handlers:
            try:
                result = handler.extract_metadata(file_path)
            except Exception:
                logger.debug("Handler %s failed for %s", type(handler).__name__, file_path)
                continue

            date = result.get("date")
            if date is not None and is_empty_date(date):
                continue  # any other date is better, and this one alone is no date

            for key, value in result.items():
                if key == "date":
                    if "date" not in merged and value is not None:
                        merged["date"] = value
                else:
                    if key not in merged:
                        merged[key] = value

            if "date" in merged:
                break  # the rest would only read the file again

        if "date" in merged:
            logger.debug("Extracted date %s from %s", merged["date"], file_path.name)
        else:
            logger.debug("No date found for %s", file_path.name)

        return merged
