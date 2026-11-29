import pytest

from esteira.dominio import PedidoEstruturado, gerar_email


@pytest.mark.parametrize(
    ("nome", "esperado"),
    [
        ("Carla Mendes", "carla.mendes@nimbus.dev"),
        ("Ana Lúcia da Conceição Gonçalves", "ana.goncalves@nimbus.dev"),
        ("  TIAGO   Prado ", "tiago.prado@nimbus.dev"),
        ("Ana D'Ávila", "ana.davila@nimbus.dev"),
        ("Carla Mendes-Rocha.", "carla.mendesrocha@nimbus.dev"),
    ],
    ids=["primeiro-e-ultimo", "acentos-particulas-e-meio", "espacos-e-maiusculas", "apostrofo", "hifen-e-ponto"],
)
def test_email_usa_primeiro_nome_e_ultimo_sobrenome_normalizados(nome: str, esperado: str):
    # Arrange: nome vindo do pedido

    # Act
    email = gerar_email(nome)

    # Assert
    assert email == esperado


def test_email_exige_nome_e_sobrenome():
    # Arrange
    nome = "Beatriz"

    # Act / Assert
    with pytest.raises(ValueError):
        gerar_email(nome)


def test_pedido_no_contrato_nao_expoe_o_email():
    # Arrange
    pedido = PedidoEstruturado(
        tipo="admissao",
        pessoa="Carla Mendes",
        time="risco",
        cargo="engenheiro-de-software",
        nivel="pleno",
        email="carla.mendes@nimbus.dev",
    )

    # Act
    contrato = pedido.para_contrato()

    # Assert
    assert contrato == {
        "tipo": "admissao",
        "pessoa": "Carla Mendes",
        "time": "risco",
        "cargo": "engenheiro-de-software",
        "nivel": "pleno",
    }
