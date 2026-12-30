"""Escolhe a localização do Reel (config/localizacoes.yaml).

A localização é um extra: qualquer problema aqui devolve None e o Reel sai sem
ela. Nunca impede uma publicação.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "localizacoes.yaml"


def escolher(legenda: str) -> dict[str, Any] | None:
    """{'nome', 'id'} da primeira cidade cadastrada citada na legenda, ou a reserva."""
    try:
        cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
        if cfg.get("ativo") is not True:
            return None
        cidades = {k: c for k, c in (cfg.get("cidades") or {}).items()
                   if str(c.get("id") or "").isdigit() and c.get("nome")}
        texto = (legenda or "").casefold()
        citadas = []
        for chave, cidade in cidades.items():
            achado = re.search(r"(?<!\w)" + re.escape(cidade["nome"].casefold()) + r"(?!\w)", texto)
            if achado:
                citadas.append((achado.start(), chave))
        chave = min(citadas)[1] if citadas else cfg.get("reserva")
        cidade = cidades.get(chave)
        return {"nome": cidade["nome"], "id": str(cidade["id"])} if cidade else None
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError) as exc:
        print(f"localização ignorada: {type(exc).__name__}")
        return None
