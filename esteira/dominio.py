"""Modelos do domínio e a regra do e-mail corporativo."""

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict

Sistema = Literal["email", "github", "chat", "nuvem"]
TipoPedido = Literal["admissao", "desligamento"]
DOMINIO_EMAIL = "nimbus.dev"


class Acesso(BaseModel):
    """Um acesso num sistema: o recurso é o endereço, o time, o canal ou o papel."""

    model_config = ConfigDict(frozen=True)

    sistema: Sistema
    recurso: str


class PedidoExtraido(BaseModel):
    """O que o agente leu do texto do RH, ainda sem conferência."""

    tipo: TipoPedido | None = None
    pessoa: str | None = None
    time_informado: str | None = None
    cargo: str | None = None
    nivel: str | None = None


class PedidoEstruturado(BaseModel):
    """Pedido conferido no diretório, pronto para a política."""

    tipo: TipoPedido
    pessoa: str
    time: str | None = None
    cargo: str | None = None
    nivel: str | None = None
    email: str

    def para_contrato(self) -> dict[str, str | None]:
        return self.model_dump(exclude={"email"})


def normalizar(texto: str) -> str:
    """Minúsculas e sem acentos, para comparar texto livre."""
    decomposto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def gerar_email(nome_completo: str) -> str:
    """Regra 3: primeiro nome e último sobrenome, minúsculos, sem acentos, separados por ponto.

    Apóstrofo, hífen e pontuação saem, para o endereço caber nos caminhos dos sistemas.
    """
    partes = [p for p in (re.sub(r"[^a-z]", "", parte) for parte in normalizar(nome_completo).split()) if p]
    if len(partes) < 2:
        raise ValueError(f"nome sem sobrenome: {nome_completo!r}")
    return f"{partes[0]}.{partes[-1]}@{DOMINIO_EMAIL}"
