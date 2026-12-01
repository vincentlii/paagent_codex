"""Compatibility CLI for the single packaged ICT catalogue validator."""

from pa_agent.ict_bot.catalog import (
    SOURCE_MANIFEST_SHA256,
    SOURCE_RELEASE_ID,
    load_catalog,
    main,
    reading_plan,
    validate_catalog,
)

__all__ = [
    "SOURCE_MANIFEST_SHA256",
    "SOURCE_RELEASE_ID",
    "load_catalog",
    "reading_plan",
    "validate_catalog",
]

if __name__ == "__main__":
    main()
