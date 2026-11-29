"""Tabelas oficiais (INSS e IRRF) e salário mínimo: busca pela IA, revisão e
gravação. Sem interface.

O que a IA acha nunca é gravado direto: a pessoa revisa. Gravar uma tabela
substitui por completo a da mesma vigência, como no site.
"""
TAB = "contracheque_tabelas_oficiais"
PAR = "contracheque_parametros_calculo"
TIPOS = (("INSS", "INSS"), ("IRRF", "IRRF"))


class ErroTabela(Exception):
    """Mensagem pronta para a pessoa."""


def _numero(v, padrao=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return padrao


def faixas_da_busca(resultado):
    """Faixas como o formulário de revisão usa."""
    saida = []
    for n, f in enumerate(resultado.get("faixas") or [], 1):
        saida.append(dict(
            faixa_ordem=int(_numero(f.get("faixa_ordem"), n)),
            valor_de=_numero(f.get("valor_de"), 0.0),
            valor_ate=_numero(f.get("valor_ate")),
            aliquota=_numero(f.get("aliquota"), 0.0),
            parcela_deduzir=_numero(f.get("parcela_deduzir"), 0.0)))
    return saida


def salvar_tabela(banco, tipo, vigencia, faixas, fonte=None):
    """Troca a tabela do tipo e da vigência pelas faixas dadas."""
    if tipo not in dict(TIPOS):
        raise ErroTabela("Escolha INSS ou IRRF.")
    if not vigencia:
        raise ErroTabela("Informe a vigência.")
    if not faixas:
        raise ErroTabela("Adicione ao menos uma faixa antes de confirmar.")
    for f in faixas:
        if f.get("valor_de") is None or f.get("aliquota") is None \
                or not f.get("faixa_ordem"):
            raise ErroTabela("Cada faixa precisa de ordem, valor inicial e alíquota.")
    for antiga in banco.listar(TAB, tipo=tipo, vigencia_inicio=vigencia):
        banco.excluir(TAB, antiga["id"])
    for f in faixas:
        banco.salvar(TAB, dict(
            tipo=tipo, vigencia_inicio=vigencia, faixa_ordem=f["faixa_ordem"],
            valor_de=f["valor_de"], valor_ate=f.get("valor_ate"),
            aliquota=f["aliquota"], parcela_deduzir=f.get("parcela_deduzir") or 0.0,
            fonte=fonte or None))
    return len(faixas)


def salvar_salario_minimo(banco, valor, vigencia):
    if valor is None or not vigencia:
        raise ErroTabela("Preencha valor e vigência antes de confirmar.")
    return banco.salvar(PAR, dict(
        chave="salario_minimo", descricao="Salário mínimo nacional vigente",
        tipo_valor="fixo", valor=valor, vigencia_inicio=vigencia))


def competencia(mes_iso):
    """'2026-11-01' -> '2026-11', o formato que o Worker espera."""
    return (mes_iso or "")[:7]
