"""Trilha de auditoria por pedido, persistida em SQLite para sobreviver a reinícios."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ESQUEMA = """
CREATE TABLE IF NOT EXISTS trilha (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id TEXT NOT NULL,
    horario TEXT NOT NULL,
    etapa TEXT NOT NULL,
    detalhe TEXT NOT NULL
)
"""


class Trilha:
    # ponytail: escrita síncrona num SQLite local (~ms), chamada também de código async;
    # mover para asyncio.to_thread se a trilha passar a ser remota ou lenta.
    def __init__(self, caminho: Path) -> None:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._caminho = caminho
        with closing(self._conectar()) as conexao, conexao:
            conexao.execute(ESQUEMA)

    def _conectar(self) -> sqlite3.Connection:
        return sqlite3.connect(self._caminho)

    def registrar(self, pedido_id: str, etapa: str, detalhe: dict[str, Any]) -> None:
        horario = datetime.now(UTC).isoformat(timespec="milliseconds")
        with closing(self._conectar()) as conexao, conexao:
            conexao.execute(
                "INSERT INTO trilha (pedido_id, horario, etapa, detalhe) VALUES (?, ?, ?, ?)",
                (pedido_id, horario, etapa, json.dumps(detalhe, ensure_ascii=False)),
            )

    def listar(self, pedido_id: str) -> list[dict[str, Any]]:
        with closing(self._conectar()) as conexao:
            linhas = conexao.execute(
                "SELECT horario, etapa, detalhe FROM trilha WHERE pedido_id = ? ORDER BY seq", (pedido_id,)
            ).fetchall()
        return [{"horario": h, "etapa": e, "detalhe": json.loads(d)} for h, e, d in linhas]
