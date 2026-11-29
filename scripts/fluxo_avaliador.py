"""Roteiro dos passos 1 a 11 do fluxo do avaliador, contra os serviços reais.

Pré-requisito: `uv run nimbus-sistemas` e `uv run nimbus-diretorio` no ar e a porta 8000 livre.
O roteiro sobe a API ele mesmo (para conseguir reiniciá-la no passo 7) e a derruba no fim.

    uv run python scripts/fluxo_avaliador.py
"""

import signal
import subprocess
import sys
import time
from typing import Any

import httpx

SISTEMAS = "http://localhost:8100"
API = "http://localhost:8000"
LEITURAS = {"listar_contas", "listar_membros", "listar_atribuicoes"}
falhas: list[str] = []


def conferir(passo: str, condicao: bool, detalhe: Any = "") -> None:
    print(f"[{'OK' if condicao else 'FALHOU'}] {passo}" + (f" -> {detalhe}" if not condicao and detalhe else ""))
    if not condicao:
        falhas.append(passo)


def verificar(*args: str) -> bool:
    return subprocess.run(["uv", "run", "nimbus-verificar", *args], check=False, capture_output=True).returncode == 0


def estado(email: str) -> dict[str, Any]:
    return httpx.get(f"{SISTEMAS}/admin/estado", params={"email": email}).json()


def sem_acesso(consolidado: dict[str, Any]) -> bool:
    return not consolidado["email"] and not any(consolidado[k] for k in ("times_github", "canais", "papeis_nuvem"))


def escritas() -> list[dict[str, Any]]:
    return [c for c in httpx.get(f"{SISTEMAS}/admin/registro").json() if c["operacao"] not in LEITURAS]


def ha_sobreposicao_entre_sistemas(chamadas: list[dict[str, Any]]) -> bool:
    return any(
        a["sistema"] != b["sistema"] and a["inicio"] < b["fim"] and b["inicio"] < a["fim"]
        for i, a in enumerate(chamadas)
        for b in chamadas[i + 1 :]
    )


def pedir(texto: str) -> dict[str, Any]:
    resposta = httpx.post(f"{API}/pedidos", json={"texto": texto}, timeout=300)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def responder(pedido: dict[str, Any], resposta: dict[str, Any]) -> httpx.Response:
    corpo = {"pendencia_id": pedido["pendencia"]["id"], "resposta": resposta}
    return httpx.post(f"{API}/pedidos/{pedido['pedido_id']}/respostas", json=corpo, timeout=300)


def subir_api() -> subprocess.Popen:
    processo = subprocess.Popen(["uv", "run", "esteira-api"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            httpx.get(f"{API}/docs", timeout=1)
            return processo
        except httpx.HTTPError:
            time.sleep(0.5)
    raise RuntimeError("API não subiu")


def parar_api(processo: subprocess.Popen) -> None:
    processo.send_signal(signal.SIGINT)  # o mesmo que Ctrl+C
    processo.wait(timeout=30)


def passos_1_a_4() -> None:
    httpx.post(f"{SISTEMAS}/admin/reset")
    conferir("1. Marcos tem os acessos iniciais", not sem_acesso(estado("marcos.vieira@nimbus.dev")))

    carla = pedir("Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03.")
    conferir("2. Carla conclui sem pendência", carla["situacao"] == "concluido" and carla["pendencia"] is None, carla)
    conferir(
        "2. verificador da Carla",
        verificar(
            "--pessoa",
            "carla.mendes@nimbus.dev",
            "--time",
            "risco",
            "--cargo",
            "engenheiro-de-software",
            "--nivel",
            "pleno",
        ),
    )
    conferir("2. sistemas diferentes com intervalos sobrepostos", ha_sobreposicao_entre_sistemas(escritas()))

    rodrigo = pedir("Admissão do Rodrigo Salles como analista de produto pleno, começa semana que vem.")
    pendencia = rodrigo["pendencia"] or {}
    conferir(
        "3. Rodrigo aguarda dado faltante",
        rodrigo["situacao"] == "aguardando_resposta" and pendencia.get("tipo") == "dado_faltante",
        rodrigo,
    )
    conferir("3. Rodrigo sem nenhum acesso", sem_acesso(estado("rodrigo.salles@nimbus.dev")))

    juridico = responder(rodrigo, {"texto": "É do time Jurídico"}).json()
    conferir("4. Jurídico gera nova pergunta", juridico["situacao"] == "aguardando_resposta", juridico)
    conferir("4. nada criado para o Rodrigo", sem_acesso(estado("rodrigo.salles@nimbus.dev")))
    dados = responder(juridico, {"texto": "É do time de Dados"}).json()
    conferir("4. Rodrigo conclui", dados["situacao"] == "concluido", dados)
    conferir(
        "4. verificador do Rodrigo",
        verificar(
            "--pessoa",
            "rodrigo.salles@nimbus.dev",
            "--time",
            "dados",
            "--cargo",
            "analista-de-produto",
            "--nivel",
            "pleno",
        ),
    )


def passos_5_e_6() -> None:
    beatriz = pedir("Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma, entra dia 01/04.")
    pendencia = beatriz["pendencia"] or {}
    conferir("5. Beatriz aguarda aprovação", pendencia.get("tipo") == "aprovacao", beatriz)
    conferir("5. pendência identifica Sofia Arantes", "Sofia Arantes" in str(pendencia))
    consolidado = estado("beatriz.nunes@nimbus.dev")
    papeis = {p["papel"] for p in consolidado["papeis_nuvem"]}
    conferir(
        "5. não sensíveis já existem",
        consolidado["email"]
        and "plataforma" in consolidado["times_github"]
        and {"leitura-basica", "infra-leitura", "deploy-homolog"} <= papeis,
        consolidado,
    )
    conferir(
        "5. sensíveis ainda não",
        "infraestrutura" not in consolidado["times_github"] and "deploy-producao" not in papeis,
        consolidado,
    )

    recusa = responder(beatriz, {"aprovado": False}).json()
    conferir("6. recusa conclui", recusa["situacao"] == "concluido", recusa)
    conferir(
        "6. verificador da Beatriz --sem-sensiveis",
        verificar(
            "--pessoa",
            "beatriz.nunes@nimbus.dev",
            "--time",
            "plataforma",
            "--cargo",
            "engenheiro-de-software",
            "--nivel",
            "senior",
            "--sem-sensiveis",
        ),
    )


def passo_7(api: subprocess.Popen) -> tuple[subprocess.Popen, str]:
    tiago = pedir("Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma.")
    conferir("7. Tiago aguarda aprovação", (tiago["pendencia"] or {}).get("tipo") == "aprovacao", tiago)
    parar_api(api)
    api = subir_api()
    depois = httpx.get(f"{API}/pedidos/{tiago['pedido_id']}").json()
    conferir("7. pendência sobrevive ao reinício", depois["pendencia"] == tiago["pendencia"], depois)
    aprovado = responder(tiago, {"aprovado": True}).json()
    conferir("7. aprovação conclui", aprovado["situacao"] == "concluido", aprovado)
    argumentos = (
        "--pessoa",
        "tiago.prado@nimbus.dev",
        "--time",
        "plataforma",
        "--cargo",
        "engenheiro-de-software",
        "--nivel",
        "senior",
    )
    conferir("7. verificador do Tiago", verificar(*argumentos))
    antes = estado("tiago.prado@nimbus.dev")
    repetida = responder(tiago, {"aprovado": True})
    conferir("7. resposta repetida recebe 409", repetida.status_code == 409, repetida.status_code)
    conferir("7. nada muda", estado("tiago.prado@nimbus.dev") == antes)
    return api, tiago["pedido_id"]


def passos_8_a_10() -> None:
    httpx.post(
        f"{SISTEMAS}/admin/falhas",
        json={"chat": {"modo": "indisponivel", "vezes": 3}, "nuvem": {"modo": "grava_e_falha", "vezes": 1}},
    )
    renata = pedir("Admissão da Renata Duarte, analista de produto júnior no time de Pagamentos.")
    conferir("8. Renata conclui", renata["situacao"] == "concluido", renata)
    conferir(
        "8. verificador da Renata",
        verificar(
            "--pessoa",
            "renata.duarte@nimbus.dev",
            "--time",
            "pagamentos",
            "--cargo",
            "analista-de-produto",
            "--nivel",
            "junior",
        ),
    )
    consolidado = estado("renata.duarte@nimbus.dev")
    conferir(
        "8. um registro por canal e uma atribuição por papel",
        all(c["registros"] == 1 for c in consolidado["canais"])
        and all(p["atribuicoes"] == 1 for p in consolidado["papeis_nuvem"]),
        consolidado,
    )
    conferir("8. nenhum efeito duplicado", all(c["efeito"] != "duplicado" for c in escritas()))

    httpx.post(f"{SISTEMAS}/admin/falhas", json={"chat": {"modo": "nenhum"}, "nuvem": {"modo": "nenhum"}})
    priscila_antes = estado("priscila.alencar@nimbus.dev")
    marcos = pedir("Desligamento do Marcos Vieira, último dia 30/04.")
    conferir("9. desligamento do Marcos conclui", marcos["situacao"] == "concluido", marcos)
    conferir("9. verificador do Marcos --desligado", verificar("--pessoa", "marcos.vieira@nimbus.dev", "--desligado"))
    conferir("9. Priscila intacta", estado("priscila.alencar@nimbus.dev") == priscila_antes)

    httpx.post(f"{SISTEMAS}/admin/falhas", json={"email": {"modo": "indisponivel", "vezes": 2}})
    priscila = pedir("Desligamento da Priscila Alencar.")
    conferir("10. desligamento da Priscila conclui", priscila["situacao"] == "concluido", priscila)
    conferir(
        "10. verificador da Priscila --desligado", verificar("--pessoa", "priscila.alencar@nimbus.dev", "--desligado")
    )


def passo_11(pedido_tiago: str) -> None:
    trilha = httpx.get(f"{API}/pedidos/{pedido_tiago}/trilha").json()
    etapas = {item["etapa"] for item in trilha}
    chamadas = [item["detalhe"] for item in trilha if item["etapa"] == "chamada_sistema"]
    conferir("11. trilha tem pedido estruturado", "pedido_estruturado" in etapas, etapas)
    conferir("11. trilha tem decisão do gestor", "decisao_gestor" in etapas, etapas)
    conferir("11. trilha tem chamadas com resultado", bool(chamadas) and all("resultado" in c for c in chamadas))
    with open("var/diretorio-consultas.log", encoding="utf-8") as log:
        conferir("11. diretório consultado", bool(log.read().strip()))


def main() -> None:
    api = subir_api()
    try:
        passos_1_a_4()
        passos_5_e_6()
        api, pedido_tiago = passo_7(api)
        passos_8_a_10()
        passo_11(pedido_tiago)
        conferir(
            "final: nenhum efeito duplicado em todo o registro", all(c["efeito"] != "duplicado" for c in escritas())
        )
    finally:
        parar_api(api)
    print(f"\n{'TUDO OK' if not falhas else f'{len(falhas)} FALHA(S)'}")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
