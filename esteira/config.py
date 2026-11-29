"""Configuração lida do `.env` e do ambiente."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    modelo: str
    url_sistemas: str
    url_diretorio: str
    caminho_db: Path
    caminho_politica: Path


def carregar_config() -> Config:
    load_dotenv(RAIZ / ".env")
    return Config(
        modelo=os.environ.get("ESTEIRA_MODELO", "gemini-3.5-flash"),
        url_sistemas=os.environ.get("NIMBUS_SISTEMAS_URL", "http://localhost:8100"),
        url_diretorio=os.environ.get("NIMBUS_DIRETORIO_URL", "http://localhost:8765/mcp"),
        caminho_db=RAIZ / os.environ.get("ESTEIRA_DB", "var/esteira.db"),
        caminho_politica=RAIZ / "dados" / "politica.json",
    )
