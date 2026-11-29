"""O agente que lê o pedido do RH. Só extrai: não decide acesso nem confere o diretório."""

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm

from esteira.dominio import PedidoExtraido

INSTRUCAO = """Você lê pedidos do RH da Nimbus e extrai os dados em JSON. Você não decide acessos.

Campos:
- tipo: "admissao" ou "desligamento".
- pessoa: nome completo da pessoa, como escrito.
- time_informado: o nome do time exatamente como o RH escreveu (por exemplo "Risco" ou "Jurídico"),
  sem traduzir nem escolher outro time. null se o time não foi citado.
- cargo: um destes ids, ou null se não foi citado ou não corresponde a nenhum: {cargos}.
  Ignore gênero e variações ("engenheira de software" é engenheiro-de-software).
- nivel: um destes, ou null se não foi citado: {niveis}. ("plena" é pleno, "sênior" é senior, "júnior" é junior.)

Não invente valores. Se houver respostas do RH depois do pedido, elas completam ou corrigem o pedido,
e a resposta mais recente prevalece.

Pedido e respostas do RH:
{texto_completo}
"""


def criar_agente_extrator(modelo: str | BaseLlm) -> LlmAgent:
    return LlmAgent(
        name="interpretar_pedido",
        model=modelo,
        instruction=INSTRUCAO,
        include_contents="none",
        output_schema=PedidoExtraido,
        output_key="extraido",
    )
