from pathlib import Path

import pytest

from esteira.dominio import Acesso
from esteira.politica import alvos_de_revogacao, calcular_plano, carregar_politica

POLITICA = carregar_politica(Path(__file__).resolve().parent.parent / "dados" / "politica.json")


def recursos(acessos: list[Acesso], sistema: str) -> set[str]:
    return {a.recurso for a in acessos if a.sistema == sistema}


def test_plataforma_senior_separa_os_sensiveis():
    # Arrange
    email = "beatriz.nunes@nimbus.dev"

    # Act
    plano = calcular_plano(POLITICA, "plataforma", "senior", email)

    # Assert
    assert set(plano.sensiveis) == {
        Acesso(sistema="github", recurso="infraestrutura"),
        Acesso(sistema="nuvem", recurso="deploy-producao"),
    }
    assert Acesso(sistema="email", recurso=email) in plano.comuns
    assert recursos(plano.comuns, "github") == {"plataforma"}
    assert recursos(plano.comuns, "chat") == {"geral", "avisos", "plataforma"}
    assert recursos(plano.comuns, "nuvem") == {"leitura-basica", "infra-leitura", "deploy-homolog"}


def test_risco_pleno_soma_os_tres_blocos_sem_sensivel():
    # Arrange
    email = "carla.mendes@nimbus.dev"

    # Act
    plano = calcular_plano(POLITICA, "risco", "pleno", email)

    # Assert
    assert plano.sensiveis == []
    assert recursos(plano.comuns, "github") == {"risco"}
    assert recursos(plano.comuns, "chat") == {"geral", "avisos", "risco"}
    assert recursos(plano.comuns, "nuvem") == {"leitura-basica", "risco-leitura", "deploy-homolog"}


def test_plano_nao_repete_acesso_que_aparece_em_dois_blocos():
    # Arrange
    politica = {
        "todos": {"email": True, "canais": ["geral"]},
        "por_time": {"pagamentos": {"canais": ["geral", "pagamentos"]}},
        "por_nivel": {"junior": {}},
        "sensiveis": {},
    }

    # Act
    plano = calcular_plano(politica, "pagamentos", "junior", "x.y@nimbus.dev")

    # Assert
    canais = [a.recurso for a in plano.comuns if a.sistema == "chat"]
    assert canais == ["geral", "pagamentos"]


def test_time_fora_da_politica_nao_gera_plano():
    # Arrange
    time_inexistente = "juridico"

    # Act / Assert
    with pytest.raises(ValueError):
        calcular_plano(POLITICA, time_inexistente, "pleno", "x.y@nimbus.dev")


def test_alvos_de_revogacao_cobrem_todos_os_times_e_canais_da_politica():
    # Arrange / Act
    alvos = alvos_de_revogacao(POLITICA)

    # Assert
    assert set(alvos.times_github) == {"pagamentos", "risco", "plataforma", "infraestrutura", "dados"}
    assert set(alvos.canais) == {"geral", "avisos", "pagamentos", "risco", "plataforma", "dados"}
