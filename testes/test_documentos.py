import os

import pytest

from contracheque import documentos, nuvem as nuvem_mod
from contracheque.banco import Banco

DOC, ITE = documentos.DOC, documentos.ITE


@pytest.fixture(autouse=True)
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACHEQUE_DADOS", str(tmp_path))


class NuvemFalsa:
    def __init__(self, leitura=None, erro_ia=None):
        self.leitura, self.erro_ia = leitura, erro_ia
        self.enviados, self.contou, self.baixou = [], 0, 0

    def checar_acesso_documentos(self):
        pass

    def caminho_novo_documento(self, nome):
        return "u/1-" + nome

    def enviar_arquivo(self, caminho, dados, mime):
        self.enviados.append((caminho, mime, len(dados)))

    def ler_contracheque(self, dados):
        if self.erro_ia:
            raise nuvem_mod.ErroLeituraIA(self.erro_ia)
        return self.leitura

    def contar_uso_ia(self):
        self.contou += 1

    def baixar_arquivo(self, caminho):
        self.baixou += 1
        return b"%PDF-baixado"


LEITURA = {
    "mesReferencia": "2026-10", "dataPagamento": "2026-11-05",
    "nomeEmpregador": "Empresa X", "totalProventos": 3000, "_provedor": "gemini",
    "itens": [
        {"codigo": "001", "descricao": "Salário", "tipo": "provento", "valor": 3000},
        {"codigo": "HE", "descricao": "Hora extra", "tipo": "provento",
         "quantidade": 2, "valor": 40},
        {"codigo": "", "descricao": "INSS", "tipo": "desconto", "valor": 300}]}


def pdf(tmp_path, conteudo=b"%PDF-1.4 teste"):
    caminho = tmp_path / "contracheque outubro.pdf"
    caminho.write_bytes(conteudo)
    return str(caminho)


def test_envia_registra_e_le(tmp_path):
    b, n = Banco(), NuvemFalsa(LEITURA)
    r = documentos.enviar_e_ler(b, n, pdf(tmp_path), "2026-11-01")
    assert r["erro"] == "" and r["doc"]["status_extracao"] == "extraido"
    assert n.enviados == [("u/1-contracheque outubro.pdf", "application/pdf", 14)]
    assert n.contou == 1
    assert os.path.exists(documentos.copia_local(r["doc"]["id"]))
    assert [f["tabela"] for f in b.fila()] == [DOC]     # um só, última versão


def test_recusa_arquivo_que_nao_e_pdf(tmp_path):
    with pytest.raises(documentos.ErroDocumento):
        documentos.enviar_e_ler(Banco(), NuvemFalsa(LEITURA),
                                pdf(tmp_path, b"nao e pdf"), "2026-11-01")


def test_falha_da_ia_mantem_o_documento(tmp_path):
    b, n = Banco(), NuvemFalsa(erro_ia="IA fora do ar")
    r = documentos.enviar_e_ler(b, n, pdf(tmp_path), "2026-11-01")
    assert r["leitura"] is None and r["erro"] == "IA fora do ar"
    assert b.listar(DOC)[0]["status_extracao"] == "pendente"
    assert n.contou == 0


def test_itens_e_cabecalho_da_leitura():
    doc = dict(mes_referencia="2026-11-01")
    itens = documentos.itens_da_leitura(LEITURA)
    assert [i["rubrica_codigo"] for i in itens] == ["001", "HE", None]
    assert itens[1]["quantidade"] == 2 and itens[2]["tipo"] == "desconto"
    cab = documentos.cabecalho_da_leitura(LEITURA, doc)
    assert cab["mes"] == "2026-10-01" and cab["total_proventos"] == 3000
    assert cab["total_descontos"] is None
    # mês ilegível cai para o do documento
    assert documentos.cabecalho_da_leitura({"mesReferencia": "x"}, doc)["mes"] \
        == "2026-11-01"


def test_confirmar_grava_documento_antes_dos_itens_e_soma_totais(tmp_path):
    b, n = Banco(), NuvemFalsa(LEITURA)
    r = documentos.enviar_e_ler(b, n, pdf(tmp_path), "2026-11-01")
    cab = documentos.cabecalho_da_leitura(LEITURA, r["doc"])
    itens = documentos.itens_da_leitura(LEITURA)
    rubricas = [dict(codigo="HE"), dict(codigo="001")]
    doc = documentos.confirmar_revisao(b, r["doc"], cab, itens, rubricas)
    assert doc["status_extracao"] == "confirmado"
    assert doc["total_proventos"] == 3000        # veio da leitura
    assert doc["total_descontos"] == 300         # em branco: soma dos itens
    assert doc["pagamento_liquido"] == 2700
    assert doc["mes_referencia"] == "2026-10-01"
    fila = [f["tabela"] for f in b.fila()]
    assert fila[0] == DOC and fila.count(ITE) == 3
    assert len(b.listar(ITE, documento_id=doc["id"])) == 3
    # rever: troca os itens, sem duplicar
    documentos.confirmar_revisao(b, doc, cab, itens[:1], rubricas)
    assert len(b.listar(ITE, documento_id=doc["id"])) == 1
    assert documentos.itens_do_documento(b, doc["id"])[0]["descricao"] == "Salário"


def test_codigo_fora_do_catalogo_marca_desconhecida(tmp_path):
    b = Banco()
    doc = b.salvar(DOC, dict(mes_referencia="2026-11-01", nome_arquivo="a.pdf",
                             storage_path="u/a.pdf", status_extracao="extraido"))
    documentos.confirmar_revisao(
        b, doc, documentos.cabecalho_do_documento(doc),
        [dict(rubrica_codigo="HE", descricao="x", tipo="provento",
              quantidade=None, valor=1.0),
         dict(rubrica_codigo="ZZ", descricao="y", tipo="provento",
              quantidade=None, valor=1.0),
         dict(rubrica_codigo=None, descricao="z", tipo="desconto",
              quantidade=None, valor=1.0)], [dict(codigo="HE")])
    por = {i["descricao"]: i["rubrica_desconhecida"]
           for i in b.listar(ITE, documento_id=doc["id"])}
    assert por == {"x": False, "y": True, "z": False}


def test_arquivo_local_baixa_so_uma_vez():
    n = NuvemFalsa()
    doc = dict(id="abc", storage_path="u/a.pdf")
    c1 = documentos.arquivo_local(n, doc)
    c2 = documentos.arquivo_local(n, doc)
    assert c1 == c2 and n.baixou == 1 and open(c1, "rb").read() == b"%PDF-baixado"


def test_leitura_de_novo_nao_rebaixa_documento_confirmado(tmp_path):
    b, n = Banco(), NuvemFalsa(LEITURA)
    r = documentos.enviar_e_ler(b, n, pdf(tmp_path), "2026-11-01")
    doc = documentos.confirmar_revisao(
        b, r["doc"], documentos.cabecalho_da_leitura(LEITURA, r["doc"]),
        documentos.itens_da_leitura(LEITURA), [])
    r2 = documentos.ler_com_ia(b, n, doc)
    assert r2["doc"]["status_extracao"] == "confirmado"
