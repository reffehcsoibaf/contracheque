"""Exportar um contracheque confirmado para o Controle Financeiro.

Sem interface. Como no site: grava direto nas tabelas financeiro_* (mesmo
projeto Supabase), então só funciona com internet. Cria um lançamento já Pago,
com o líquido como valor e um item por rubrica (descontos negativos). Exportar
de novo apaga o lançamento anterior e cria outro.
"""
import datetime
import logging

from contracheque import documentos, formatos
from contracheque import nuvem as nuvem_mod

log = logging.getLogger("contracheque.exportacao")

MAPA = "contracheque_categoria_mapa"
CONFIG = "contracheque_config_exportacao"


class ErroExportacao(Exception):
    """Mensagem pronta para a pessoa."""


def titulo(texto):
    """'JOSE DA SILVA' -> 'Jose Da Silva', como o site (paraTituloDeCaso)."""
    if not texto:
        return ""
    saida, inicio = [], True
    for letra in texto.strip().lower():
        saida.append(letra.upper() if inicio and not letra.isspace()
                     and letra != "/" else letra)
        inicio = letra.isspace() or letra == "/"
    return "".join(saida)


def configuracao(banco):
    lista = banco.listar(CONFIG)
    return lista[0] if lista else {}


def mapa_categorias(banco):
    return {m["categoria_contracheque"]: m["categoria_financeiro"]
            for m in banco.listar(MAPA)}


def proposta(banco, doc):
    """Valores iniciais do formulário de exportação."""
    cfg = configuracao(banco)
    return dict(
        data=doc.get("data_pagamento") or "",
        banco=cfg.get("banco_padrao") or "",
        credor=titulo(doc.get("nome_funcionario")) or cfg.get("credor_padrao") or "",
        devedor=titulo(doc.get("nome_empregador")) or cfg.get("devedor_padrao") or "")


def itens_para_exportar(banco, doc, rubricas):
    """Um item por linha do contracheque, com a categoria sugerida pelo
    mapeamento e o valor com sinal (desconto negativo)."""
    mapa = mapa_categorias(banco)
    por_codigo = {r["codigo"]: r for r in rubricas}
    saida = []
    for i in documentos.itens_do_documento(banco, doc["id"]):
        rub = por_codigo.get(i.get("rubrica_codigo"))
        generica = rub["categoria"] if rub and rub.get("categoria") else (
            "outros_proventos" if i["tipo"] == "provento" else "outros_descontos")
        valor = abs(i["valor"] or 0)
        saida.append(dict(
            descricao=i["descricao"], tipo=i["tipo"],
            valor=-valor if i["tipo"] == "desconto" else valor,
            categoria=mapa.get(generica, "")))
    return saida


def exportar(banco, nuvem, doc, data, banco_nome, credor, devedor, itens):
    """Chamar fora da thread da janela. `itens`: dicts com descricao, valor
    (já com sinal) e categoria. Devolve o documento atualizado."""
    if doc.get("status_extracao") != "confirmado":
        raise ErroExportacao("Confirme a revisão do contracheque antes de exportar.")
    if not (doc.get("pagamento_liquido") or 0) > 0:
        raise ErroExportacao("Este contracheque não tem líquido a exportar.")
    if not data:
        raise ErroExportacao("Informe a data do lançamento.")
    if not banco_nome:
        raise ErroExportacao("Informe o banco ou cartão.")
    if doc.get("financeiro_lancamento_id"):
        nuvem.excluir_lancamento_financeiro(doc["financeiro_lancamento_id"])
    erro_itens = None
    try:
        novo = nuvem.criar_lancamento_financeiro(
            dict(data_origem=data, valor=doc["pagamento_liquido"],
                 banco=banco_nome, credor=credor or None,
                 devedor=devedor or None, pago=True),
            [dict(valor=i["valor"], categoria=i.get("categoria") or None,
                  descricao=i.get("descricao") or None) for i in itens])
    except nuvem_mod.ErroItensFinanceiro as e:
        novo, erro_itens = e.lancamento_id, str(e)
    agora = datetime.datetime.now(datetime.timezone.utc).isoformat()
    doc = banco.salvar(documentos.DOC, dict(
        doc, financeiro_lancamento_id=novo, financeiro_exportado_em=agora))
    banco.salvar(CONFIG, dict(
        configuracao(banco), user_id=nuvem.sessao["user_id"],
        banco_padrao=banco_nome, credor_padrao=credor or None,
        devedor_padrao=devedor or None, updated_at=agora))
    nuvem.registrar_opcoes_financeiro(
        [("banco", banco_nome)]
        + ([("credor", credor)] if credor else [])
        + ([("devedor", devedor)] if devedor else [])
        + [("categoria", c) for c in
           sorted({i["categoria"] for i in itens if i.get("categoria")})])
    if erro_itens:
        raise ErroExportacao(
            "O lançamento foi criado no Financeiro, mas os itens não foram "
            "salvos (%s). Exporte de novo para refazer." % erro_itens)
    return doc


def rotulo_estado(doc):
    if doc.get("status_extracao") != "confirmado":
        return ""
    if not (doc.get("pagamento_liquido") or 0) > 0:
        return "Sem líquido a exportar"
    if doc.get("financeiro_lancamento_id"):
        return "Exportado em %s" % formatos.texto_data(
            (doc.get("financeiro_exportado_em") or "")[:10])
    return ""
