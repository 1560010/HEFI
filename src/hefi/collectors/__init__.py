"""Data-source collectors (one module per source)."""

from hefi.collectors.base import BaseCollector, CollectorResult

COLLECTOR_REGISTRY: dict[str, type[BaseCollector]] = {}


def register(cls: type[BaseCollector]) -> type[BaseCollector]:
    COLLECTOR_REGISTRY[cls.source_id] = cls
    return cls


def get_collector(source_id: str) -> type[BaseCollector]:
    if source_id not in COLLECTOR_REGISTRY:
        # Import side-effects populate the registry.
        from hefi.collectors import (  # noqa: F401
            bis,
            china_nbs,
            china_pboc,
            eurostat,
            faostat,
            ilostat,
            oecd,
            un_sdg,
            wid,
            world_bank_pip,
            world_bank_wdi,
        )
    if source_id not in COLLECTOR_REGISTRY:
        raise KeyError(f"Unknown collector: {source_id}")
    return COLLECTOR_REGISTRY[source_id]


__all__ = [
    "BaseCollector",
    "CollectorResult",
    "COLLECTOR_REGISTRY",
    "register",
    "get_collector",
]
