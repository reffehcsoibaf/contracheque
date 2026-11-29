"""Contracheques oficiais em PDF: envio, leitura pela IA, revisão e cópia local.

Sem interface. O que a IA lê nunca vai direto para os itens: a pessoa revisa
(`confirmar_revisao`) e só então os itens e o documento são gravados. O
documento é gravado ANTES dos itens, porque a fila de envio segue a ordem e o
servidor exige que o documento exista.
"""
import logging
import os
import shutil

from contracheque import config, formatos
from contracheque import nuvem as nuvem_mod

log = logging.getLogger("contracheque.documentos")

DOC = "contracheque_documentos_oficiais"
ITE = "contracheque_itens_oficiais"

PROVEDORES = {"gemini": "Gemini", "workers-ai": "Cloudflare Workers AI",
              "anthropic": "Anthropic"}
SITUACOES = {"pendente": "Pendente", "extraido": "Lido, falta revisar",
             "confirmado": "Confirmado", "erro": "Erro"}


class ErroDocumento(Exception):
    """Problema que a pessoa pode entender e resolver; a mensagem é para ela."""


def copia_local(doc_id):
    return os.path.join(config.pasta_documentos(), doc_id + ".pdf")


def arquivo_local(nuvem, doc):
    """O PDF do documento no disco; baixa do servidor na primeira vez."""
    caminho = copia_local(doc["id"])
    if os.path.exists(caminho):
        return caminho
    if not doc.get("storage_path"):
        raise ErroDocumento("Este documento não tem arquivo no servidor.")
    dados = nuvem.baixar_arquivo(doc["storage_path"])
    if not dados:
        raise ErroDocumento("O arquivo não foi encontrado no servidor.")
    with open(caminho + ".tmp", "wb") as f:
        f.write(dados)
    os.replace(caminho + ".tmp", caminho)
    return caminho


def enviar_e_ler(banco, nuvem, caminho, mes):
    """Envia o PDF, registra o documento e pede a leitura à IA. Chamar fora
    da thread da janela. Devolve dict(doc, leitura, erro): se só a IA falhou,
    o documento fica registrado e `erro` traz o motivo."""
    with open(caminho, "rb") as f:
        dados = f.read()
    if not dados.startswith(b"%PDF"):
        raise ErroDocumento("O arquivo escolhido não parece ser um PDF.")
    nuvem.checar_acesso_documentos()
    nome = os.path.basename(caminho)
    destino = nuvem.caminho_novo_documento(nome)
    nuvem.enviar_arquivo(destino, dados, "application/pdf")
    doc = banco.salvar(DOC, dict(mes_referencia=mes, nome_arquivo=nome,
                                 storage_path=destino,
                                 status_extracao="pendente"))
    shutil.copyfile(caminho, copia_local(doc["id"]))
    return ler_com_ia(banco, nuvem, doc, dados)


def ler_com_ia(banco, nuvem, doc, dados=None):
    """Lê (ou lê de novo) um documento já registrado."""
    if dados is None:
        with open(arquivo_local(nuvem, doc), "rb") as f:
            dados = f.read()
    try:
        leitura = nuvem.ler_contracheque(dados)
    except nuvem_mod.ErroLeituraIA as e:
        return dict(doc=doc, leitura=None, erro=str(e))
    if doc.get("status_extracao") != "confirmado":
        doc = banco.salvar(DOC, dict(id=doc["id"], status_extracao="extraido"))
    nuvem.contar_uso_ia()
    return dict(doc=doc, leitura=leitura, erro="")


def _numero(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def itens_da_leitura(leitura):
    """Os itens que a IA devolveu, no formato usado pela revisão."""
    saida = []
    for i in leitura.get("itens") or []:
        saida.append(dict(
            rubrica_codigo=(str(i.get("codigo") or "").strip() or None),
            descricao=str(i.get("descricao") or "").strip(),
            tipo="desconto" if i.get("tipo") == "desconto" else "provento",
            quantidade=_numero(i.get("quantidade")),
            valor=_numero(i.get("valor")) or 0.0))
    return saida


def itens_do_documento(banco, doc_id):
    return [dict(rubrica_codigo=i.get("rubrica_codigo"),
                 descricao=i["descricao"], tipo=i["tipo"],
                 quantidade=i.get("quantidade"), valor=i.get("valor") or 0.0)
            for i in sorted(banco.listar(ITE, documento_id=doc_id),
                            key=lambda x: x.get("created_at") or "")]


def cabecalho_da_leitura(leitura, doc):
    """Valores iniciais dos campos do documento na revisão."""
    try:
        mes = formatos.ler_mes(leitura.get("mesReferencia") or "")
    except ValueError:
        mes = None
    return dict(
        mes=mes or doc["mes_referencia"],
        data_pagamento=leitura.get("dataPagamento") or None,
        nome_empregador=leitura.get("nomeEmpregador") or "",
        nome_funcionario=leitura.get("nomeFuncionario") or "",
        total_proventos=_numero(leitura.get("totalProventos")),
        total_descontos=_numero(leitura.get("totalDescontos")),
        pagamento_liquido=_numero(leitura.get("pagamentoLiquido")))


def cabecalho_do_documento(doc):
    return dict(
        mes=doc["mes_referencia"], data_pagamento=doc.get("data_pagamento"),
        nome_empregador=doc.get("nome_empregador") or "",
        nome_funcionario=doc.get("nome_funcionario") or "",
        total_proventos=doc.get("total_proventos"),
        total_descontos=doc.get("total_descontos"),
        pagamento_liquido=doc.get("pagamento_liquido"))


def confirmar_revisao(banco, doc, cab, itens, rubricas):
    """Grava o documento como confirmado e troca os itens pelos revisados.
    Totais em branco viram a soma dos itens, como no site."""
    prov = sum(i["valor"] for i in itens if i["tipo"] == "provento")
    desc = sum(i["valor"] for i in itens if i["tipo"] == "desconto")
    total_prov = cab["total_proventos"] if cab.get("total_proventos") is not None else prov
    total_desc = cab["total_descontos"] if cab.get("total_descontos") is not None else desc
    liquido = (cab["pagamento_liquido"] if cab.get("pagamento_liquido") is not None
               else total_prov - total_desc)
    doc = banco.salvar(DOC, dict(
        id=doc["id"], mes_referencia=cab["mes"],
        data_pagamento=cab.get("data_pagamento"),
        nome_empregador=(cab.get("nome_empregador") or "").strip() or None,
        nome_funcionario=(cab.get("nome_funcionario") or "").strip() or None,
        total_proventos=total_prov, total_descontos=total_desc,
        pagamento_liquido=liquido, status_extracao="confirmado"))
    for antigo in banco.listar(ITE, documento_id=doc["id"]):
        banco.excluir(ITE, antigo["id"])
    conhecidos = {r["codigo"] for r in rubricas}
    for i in itens:
        codigo = i.get("rubrica_codigo")
        banco.salvar(ITE, dict(
            documento_id=doc["id"], rubrica_codigo=codigo,
            descricao=i["descricao"], tipo=i["tipo"],
            quantidade=i.get("quantidade"), valor=i["valor"],
            rubrica_desconhecida=bool(codigo) and codigo not in conhecidos))
    return doc
