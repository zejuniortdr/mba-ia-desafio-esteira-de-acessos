"""Conferência do pedido extraído contra o diretório (regra 5).

O modelo só leu o texto. Aqui o código decide, consultando o diretório pelo
MCP, se o pedido está completo e se time, cargo, nível e pessoa existem.
Qualquer lacuna vira pergunta ao RH; nada é inventado.
"""

from typing import Any, Protocol

from pydantic import BaseModel

from esteira.dominio import PedidoEstruturado, PedidoExtraido, gerar_email, normalizar


class Diretorio(Protocol):
    async def listar_cargos(self) -> tuple[list[dict[str, Any]], list[str]]: ...
    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any] | None: ...
    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any] | None: ...


class Conferencia(BaseModel):
    pedido: PedidoEstruturado | None = None
    gestor: dict[str, str] | None = None
    perguntas: list[str] = []


async def conferir(extraido: PedidoExtraido, diretorio: Diretorio, texto: str | None = None) -> Conferencia:
    """Confere o extraído. Com `texto`, um time que o RH não escreveu conta como não informado."""
    if texto is not None and extraido.time_informado and normalizar(extraido.time_informado) not in normalizar(texto):
        extraido = extraido.model_copy(update={"time_informado": None})
    if extraido.tipo is None:
        return Conferencia(perguntas=["O pedido é de admissão ou de desligamento?"])
    if not extraido.pessoa or len(extraido.pessoa.split()) < 2:
        return Conferencia(perguntas=["Qual é o nome completo da pessoa?"])
    if extraido.tipo == "desligamento":
        return await _conferir_desligamento(extraido.pessoa, diretorio)
    return await _conferir_admissao(extraido, extraido.pessoa, diretorio)


async def _conferir_desligamento(pessoa: str, diretorio: Diretorio) -> Conferencia:
    colaborador = await diretorio.consultar_colaborador(pessoa)
    if colaborador is None:
        return Conferencia(perguntas=[f"Não encontrei {pessoa} no diretório. Qual é o nome completo ou o e-mail?"])
    pedido = PedidoEstruturado(
        tipo="desligamento",
        pessoa=colaborador["nome"],
        time=colaborador["time"],
        cargo=colaborador["cargo"],
        nivel=colaborador["nivel"],
        email=colaborador["email"],
    )
    return Conferencia(pedido=pedido)


async def _conferir_admissao(extraido: PedidoExtraido, pessoa: str, diretorio: Diretorio) -> Conferencia:
    cargos, niveis = await diretorio.listar_cargos()
    time = await _resolver_time(extraido.time_informado, diretorio)
    perguntas = _perguntas_de_time(extraido.time_informado, time, pessoa)
    if extraido.cargo not in {c["id"] for c in cargos}:
        perguntas.append(f"Qual é o cargo de {pessoa}? Opções: {', '.join(c['id'] for c in cargos)}.")
    if extraido.nivel not in niveis:
        perguntas.append(f"Qual é o nível de {pessoa}? Opções: {', '.join(niveis)}.")
    if perguntas or time is None:
        return Conferencia(perguntas=perguntas)
    pedido = PedidoEstruturado(
        tipo="admissao",
        pessoa=pessoa,
        time=time["id"],
        cargo=extraido.cargo,
        nivel=extraido.nivel,
        email=gerar_email(pessoa),
    )
    gestor = {"nome": time["gestor"]["nome"], "email": time["gestor"]["email"]}
    return Conferencia(pedido=pedido, gestor=gestor)


async def _resolver_time(informado: str | None, diretorio: Diretorio) -> dict[str, Any] | None:
    if not informado:
        return None
    return await diretorio.consultar_time(informado)


def _perguntas_de_time(informado: str | None, time: dict[str, Any] | None, pessoa: str) -> list[str]:
    if time is not None:
        return []
    if not informado:
        return [f"Qual é o time de {pessoa}?"]
    return [f"Não existe o time {informado} no diretório. Qual é o time de {pessoa}?"]
