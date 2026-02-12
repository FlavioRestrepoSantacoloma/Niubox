"""Adapter registry – instantiates and returns all configured adapters."""
from __future__ import annotations

import logging

from src.adapters.base import BaseAdapter, PlaceholderAdapter
from src.adapters.dapre import DapreAdapter
from src.adapters.minhacienda import MinhaciendaAdapter
from src.adapters.mincit import MincitAdapter
from src.adapters.minsalud import MinsaludAdapter
from src.adapters.mintransporte import MintransporteAdapter
from src.adapters.minvivienda import MinviviendaAdapter
from src.adapters.superfinanciera import SuperfinancieraAdapter
from src.adapters.supersalud import SupersaludAdapter
from src.adapters.supersociedades import SupersociedadesAdapter
from src.adapters.supertransporte import SupertransporteAdapter
from src.core.config import settings

logger = logging.getLogger(__name__)


def get_all_adapters() -> list[BaseAdapter]:
    """Return all regulatory source adapters, respecting config toggles."""
    adapters: list[BaseAdapter] = [
        DapreAdapter(),
        MintransporteAdapter(),
        SupertransporteAdapter(),
        MinhaciendaAdapter(),
        MincitAdapter(),
        MinviviendaAdapter(),
        MinsaludAdapter(),
        SupersaludAdapter(),
        SupersociedadesAdapter(),
        SuperfinancieraAdapter(),
    ]

    # Placeholder adapters (TBD / not loading)
    placeholders = [
        PlaceholderAdapter(
            name="ministerio_trabajo",
            issuing_entity="Ministerio del Trabajo",
        ),
        PlaceholderAdapter(
            name="sic",
            issuing_entity="Superintendencia de Industria y Comercio",
        ),
        PlaceholderAdapter(
            name="urf",
            issuing_entity="URF",
        ),
        PlaceholderAdapter(
            name="fontur",
            issuing_entity="Fontur",
        ),
        PlaceholderAdapter(
            name="procolombia",
            issuing_entity="Procolombia",
        ),
        PlaceholderAdapter(
            name="adres",
            issuing_entity="ADRES",
        ),
    ]

    # Apply config toggles to placeholders
    source_toggles = settings.sources
    for ph in placeholders:
        toggle_value = getattr(source_toggles, ph.name, False)
        ph.enabled = toggle_value
        adapters.append(ph)

    return adapters


def get_enabled_adapters() -> list[BaseAdapter]:
    """Return only enabled adapters."""
    return [a for a in get_all_adapters() if a.enabled]
