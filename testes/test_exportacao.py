import pytest

from contracheque import documentos, exportacao
from contracheque import nuvem as nuvem_mod
from contracheque.banco import Banco

DOC, ITE = documentos.DOC, documentos.ITE


@pytest.fixture(autouse=True)
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACHEQUE_DADOS", str(tmp_path))


class NuvemFinanceiro:
    sessao = {"user_id": "u1"}

    def __init__(self, falha_itens=False):
        self.falha_itens = falha_itens
        self.excluidos, self.criados, self.opcoes = [], [], []

    def excluir_lancamento_financeiro(self, lid):
        self.excluidos.append(lid)

    def criar_lancamento_financeiro(self, lancamento, itens):
        self.criados.append((lancamento, itens))
        if self.falha_itens:
            raise nuvem_mod.ErroItensFinanceiro(77, "O servidor respondeu 500.")
        return 77

    def registrar_opcoes_financeiro(self, opcoes):
        self.opcoes += opcoes


def documento(b, **extra):
    doc = b.salvar(DOC, dict(
        mes_referencia="2026-10-01", nome_arquivo="a.pdf", storage_path="u/a.pdf",
        status_extracao="confirmado", pagamento_liquido=2060.0,
        data_pagamento="2026-11-05", nome_funcionario="JOSE DA SILVA",
        nome_empregador="EMPRESA X / FILIAL", **extra))
    for d, t, v, c in (("Salário", "provento", 2240, "001"),
                       ("INSS", "descontos", 180, "")):
        b.salvar(ITE, dict(documento_id=doc["id"], descricao=d,
                           tipo="desconto" if d == "INSS" else t, valor=v,
                           rubrica_codigo=c or None))
    return doc


RUBRICAS = [dict(codigo="001", categoria="salario_base")]


def test_saldo_devedor_entra_na_exportacao_e_soma_o_liquido():
    from contracheque import resumos
    b = Banco()
    doc = documento(b)
    b.salvar(ITE, dict(documento_id=doc["id"], descricao="Saldo dev. mês anterior",
                       tipo="desconto", valor=300, rubrica_codigo="563"))
    rubricas = RUBRICAS + [dict(codigo="563", categoria="saldo_devedor")]
    itens = exportacao.itens_para_exportar(b, doc, rubricas)
    assert sorted(i["descricao"] for i in itens) == ["INSS", "Saldo dev. mês anterior", "Salário"]
    assert "saldo_devedor" in dict(resumos.ROTULOS_CATEGORIA)


def test_titulo_como_o_site():
    assert exportacao.titulo("JOSE DA SILVA") == "Jose Da Silva"
    assert exportacao.titulo("empresa x / filial") == "Empresa X / Filial"
    assert exportacao.titulo(None) == ""


def test_proposta_usa_nomes_do_documento_e_banco_lembrado():
    b = Banco()
    doc = documento(b)
    b.salvar(exportacao.CONFIG, dict(user_id="u1", banco_padrao="Caixa",
                                     credor_padrao="X", devedor_padrao="Y"))
    p = exportacao.proposta(b, doc)
    assert p == dict(data="2026-11-05", banco="Caixa", credor="Jose Da Silva",
                     devedor="Empresa X / Filial")


def test_itens_com_sinal_e_categoria_do_mapa():
    b = Banco()
    doc = documento(b)
    b.salvar(exportacao.MAPA, dict(categoria_contracheque="salario_base",
                                   categoria_financeiro="Salário"))
    itens = exportacao.itens_para_exportar(b, doc, RUBRICAS)
    por = {i["descricao"]: i for i in itens}
    assert por["Salário"]["valor"] == 2240 and por["Salário"]["categoria"] == "Salário"
    assert por["INSS"]["valor"] == -180 and por["INSS"]["categoria"] == ""


def test_exportar_cria_lanca_e_guarda_o_vinculo():
    b, n = Banco(), NuvemFinanceiro()
    doc = documento(b)
    itens = [dict(descricao="Salário", valor=2240, categoria="Salário"),
             dict(descricao="INSS", valor=-180, categoria="")]
    for f in b.fila():
        b.concluir(f["seq"])
    novo = exportacao.exportar(b, n, doc, "2026-11-05", "Caixa", "Jose", "", itens)
    lanc, enviados = n.criados[0]
    assert lanc == dict(data_origem="2026-11-05", valor=2060.0, banco="Caixa",
                        credor="Jose", devedor=None, pago=True)
    assert enviados[1] == dict(valor=-180, categoria=None, descricao="INSS")
    assert novo["financeiro_lancamento_id"] == 77 and n.excluidos == []
    cfg = exportacao.configuracao(b)
    assert cfg["banco_padrao"] == "Caixa" and cfg["user_id"] == "u1"
    assert ("banco", "Caixa") in n.opcoes and ("categoria", "Salário") in n.opcoes
    assert ("devedor", "") not in n.opcoes
    assert sorted(f["tabela"] for f in b.fila()) == sorted([DOC, exportacao.CONFIG])


def test_reexportar_apaga_o_lancamento_anterior():
    b, n = Banco(), NuvemFinanceiro()
    doc = documento(b, financeiro_lancamento_id=50)
    exportacao.exportar(b, n, doc, "2026-11-05", "Caixa", "", "", [])
    assert n.excluidos == [50]


def test_falha_nos_itens_guarda_o_vinculo_e_avisa():
    b, n = Banco(), NuvemFinanceiro(falha_itens=True)
    doc = documento(b)
    with pytest.raises(exportacao.ErroExportacao, match="itens"):
        exportacao.exportar(b, n, doc, "2026-11-05", "Caixa", "", "",
                            [dict(descricao="a", valor=1)])
    assert b.obter(DOC, doc["id"])["financeiro_lancamento_id"] == 77


@pytest.mark.parametrize("extra, texto", [
    (dict(status_extracao="extraido"), "Confirme"),
    (dict(pagamento_liquido=0), "líquido"),
])
def test_recusas(extra, texto):
    b = Banco()
    doc = dict(documento(b), **extra)
    with pytest.raises(exportacao.ErroExportacao, match=texto):
        exportacao.exportar(b, NuvemFinanceiro(), doc, "2026-11-05", "C", "", "", [])


def test_exige_data_e_banco():
    b = Banco()
    doc = documento(b)
    with pytest.raises(exportacao.ErroExportacao, match="data"):
        exportacao.exportar(b, NuvemFinanceiro(), doc, "", "C", "", "", [])
    with pytest.raises(exportacao.ErroExportacao, match="banco"):
        exportacao.exportar(b, NuvemFinanceiro(), doc, "2026-11-05", "", "", "", [])


def test_vinculo_vai_como_inteiro_ao_servidor():
    b = Banco()
    doc = documento(b, financeiro_lancamento_id=77)
    enviado = {}
    n = nuvem_mod.Nuvem.__new__(nuvem_mod.Nuvem)
    n.sessao = {"user_id": "u1"}
    n.enviar_item(b.fila()[0] if b.fila()[0]["tabela"] == DOC else
                  [f for f in b.fila() if f["tabela"] == DOC][0], "tok",
                  lambda url, corpo=None, **k: enviado.update(corpo))
    assert enviado["financeiro_lancamento_id"] == 77
    assert isinstance(enviado["financeiro_lancamento_id"], int)
