"""Garantia 1: a lista de acessos sai da política, calculada em código."""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from esteira.dominio import Acesso, Sistema

BLOCOS = ("todos", "por_time", "por_nivel")
CHAVES: dict[str, Sistema] = {"times_github": "github", "canais": "chat", "papeis_nuvem": "nuvem"}

Politica = dict[str, Any]


class PlanoDeAcessos(BaseModel):
    comuns: list[Acesso]
    sensiveis: list[Acesso]


class AlvosDeRevogacao(BaseModel):
    times_github: list[str]
    canais: list[str]


def carregar_politica(caminho: Path) -> Politica:
    with caminho.open(encoding="utf-8") as arquivo:
        return json.load(arquivo)


def _camadas(politica: Politica, time: str, nivel: str) -> list[dict[str, Any]]:
    if time not in politica["por_time"]:
        raise ValueError(f"time fora da política: {time}")
    if nivel not in politica["por_nivel"]:
        raise ValueError(f"nível fora da política: {nivel}")
    return [politica["todos"], politica["por_time"][time], politica["por_nivel"][nivel]]


def calcular_plano(politica: Politica, time: str, nivel: str, email: str) -> PlanoDeAcessos:
    """Soma `todos`, o bloco do time e o bloco do nível, sem repetir, e separa os sensíveis."""
    camadas = _camadas(politica, time, nivel)
    acessos: list[Acesso] = []
    if any(camada.get("email", False) for camada in camadas):
        acessos.append(Acesso(sistema="email", recurso=email))
    for chave, sistema in CHAVES.items():
        acessos += [Acesso(sistema=sistema, recurso=r) for camada in camadas for r in camada.get(chave, [])]
    sensiveis = {Acesso(sistema=s, recurso=r) for c, s in CHAVES.items() for r in politica["sensiveis"].get(c, [])}
    unicos = list(dict.fromkeys(acessos))
    return PlanoDeAcessos(
        comuns=[a for a in unicos if a not in sensiveis],
        sensiveis=[a for a in unicos if a in sensiveis],
    )


def _todos_os_valores(politica: Politica, chave: str) -> list[str]:
    blocos = [politica["todos"], *politica["por_time"].values(), *politica["por_nivel"].values()]
    return list(dict.fromkeys(valor for bloco in blocos for valor in bloco.get(chave, [])))


def alvos_de_revogacao(politica: Politica) -> AlvosDeRevogacao:
    """Todos os times do GitHub e canais que aparecem na política, inclusive os sensíveis."""
    return AlvosDeRevogacao(
        times_github=_todos_os_valores(politica, "times_github"),
        canais=_todos_os_valores(politica, "canais"),
    )
