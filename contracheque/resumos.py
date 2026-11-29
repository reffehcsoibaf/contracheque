"""Textos de resumo do mês (aba Resumo e áreas de leitura), sem interface."""
from contracheque import formatos, regras

ROTULOS_CATEGORIA = (
    ("salario_base", "Salário-base"), ("inss", "INSS"), ("irrf", "IRRF"),
    ("decimo_terceiro", "13º salário"), ("ferias", "Férias"),
    ("adiantamento", "Adiantamento"),
    ("adicional_insalubridade", "Adicional de insalubridade"),
    ("adicional_tempo_servico", "Adicional por tempo de serviço"),
    ("atestado_afastamento", "Atestado / afastamento"),
    ("bonificacao", "Bonificação / PPR"), ("reembolso", "Reembolso"),
    ("plano_saude", "Plano de saúde"),
    ("vale_refeicao_alimentacao", "Vale-refeição / alimentação"),
    ("mensalidade_associativa", "Mensalidade sindical / associativa"),
    ("emprestimo_consignado", "Empréstimo consignado"),
    ("falta_atraso", "Falta / atraso"),
    ("saldo_devedor", "Saldo devedor"),
    ("outros_proventos", "Outros proventos"),
    ("outros_descontos", "Outros descontos"))

UNIDADES = (
    ("valor_fixo_evento", "Valor fixo por evento (ex.: 1 refeição = R$ X)"),
    ("salario_por_dia", "Salário-base ÷ dias do mês (ex.: 1 falta)"),
    ("salario_por_hora",
     "Salário-base ÷ carga horária mensal (ex.: 1 hora de atraso)"),
    ("sem_calculo",
     "Só registrar data/quantidade, sem calcular valor (ex.: atestado médico)"))
ROTULO_UNIDADE = {
    "valor_fixo_evento": "Valor fixo/evento", "salario_por_dia": "Salário ÷ dia",
    "salario_por_hora": "Salário ÷ hora", "sem_calculo": "Sem cálculo automático"}


def salario_atual(salarios):
    """O de vigência mais recente (como o site: a primeira linha por data
    decrescente), ou None."""
    return max(salarios, key=lambda s: s["vigencia_inicio"], default=None)


def _pct(v):
    """12.0 -> "12%"; 7.5 -> "7,5%"."""
    if v is None:
        return "—"
    return (formatos.texto_numero(v, 0) if float(v).is_integer()
            else formatos.texto_numero(v)) + "%"


def _moeda(v):
    return "—" if v is None else regras.formatar_moeda(v)


def texto_do_mes(mes, lancamentos, rubricas, salarios, tabelas, parametros,
                 hoje=None):
    """O conteúdo da aba Resumo, linha por linha (lido pelo leitor de tela
    com as setas)."""
    sal = salario_atual(salarios)
    prov, desc, liq = regras.resumo_mes(lancamentos, rubricas)
    auto = regras.calcular_automatico(
        float(sal["valor"]) if sal else None, lancamentos, rubricas, tabelas,
        parametros, hoje)
    linhas = ["Salário-base atual: " + (
        "%s, vigente desde %s" % (_moeda(sal["valor"]),
                                   formatos.texto_data(sal["vigencia_inicio"]))
        if sal else "não cadastrado"),
        "",
        "Mês corrente, referente a " + formatos.mes_por_extenso(mes),
        "Proventos lançados: " + _moeda(prov),
        "Descontos lançados: " + _moeda(desc),
        "Líquido estimado: " + _moeda(liq),
        "",
        "INSS e IRRF calculados automaticamente (estimativa; não substitui o "
        "contracheque oficial)"]
    if auto.inss is None:
        linhas.append(auto.observacao)
    else:
        faixa_inss = ("%s, %s" % (auto.faixa_inss[0], _pct(auto.faixa_inss[1]))
                      if auto.faixa_inss and auto.faixa_inss[0] is not None
                      else "—")
        linhas += [
            "Base de cálculo (bruto tributável): " + _moeda(auto.base_bruta),
            "INSS (faixa %s): %s" % (faixa_inss, _moeda(auto.inss)),
            "Base do IRRF: " + _moeda(auto.base_irrf),
            "IRRF (faixa %s): %s" % (_pct(auto.faixa_irrf), _moeda(auto.irrf)),
            auto.observacao]
    linhas += ["", "Adicional de insalubridade (sobre o salário mínimo vigente)"]
    if auto.insalubridade is None:
        linhas.append("Salário mínimo vigente não cadastrado.")
    else:
        linhas += ["Salário mínimo vigente: " + _moeda(auto.salario_minimo),
                   "Insalubridade (%s): %s" % (_pct(auto.percentual_insalubridade),
                                               _moeda(auto.insalubridade))]
    return "\n".join(linhas)


def texto_recorrentes(lancamentos, rubricas):
    """Histórico dos dias registrados em cada rubrica recorrente."""
    por_codigo = {r["codigo"]: r for r in rubricas}
    grupos = {}
    for l in lancamentos:
        rub = por_codigo.get(l.get("rubrica_codigo"))
        if rub and rub.get("lancamento_recorrente"):
            grupos.setdefault(rub["codigo"], []).append(l)
    if not grupos:
        return "Nenhum lançamento recorrente neste mês ainda."
    saida = []
    for codigo, itens in grupos.items():
        qtd = sum(float(l.get("quantidade") or 0) for l in itens)
        total = sum(float(l["valor_calculado"]) for l in itens
                    if l.get("valor_calculado") is not None)
        datas = [formatos.texto_data(l["data_evento"])[:5]
                 for l in sorted(itens, key=lambda x: x.get("data_evento") or "")
                 if l.get("data_evento")]
        saida.append("%s: %d registro(s), total %s%s. %s" % (
            por_codigo[codigo]["descricao"], len(itens),
            formatos.texto_numero(qtd).rstrip("0").rstrip(",") or "0",
            ", " + regras.formatar_moeda(total) if total > 0 else "",
            ", ".join(datas) if datas else "Sem datas registradas."))
    return "\n".join(saida)


def texto_itens_oficiais(documentos, itens):
    """Itens dos documentos oficiais do mês, para comparar com os lançamentos."""
    if not documentos:
        return "Nenhum documento oficial confirmado para este mês ainda."
    do_mes = [i for i in itens
              if i["documento_id"] in {d["id"] for d in documentos}]
    if not do_mes:
        return "Documento oficial enviado, mas ainda sem itens confirmados."
    # O nome do arquivo e o tipo aparecem uma vez como título, não a cada
    # linha: o leitor de tela repetiria tudo em cada item.
    blocos = []
    for d in documentos:
        deste = [i for i in do_mes if i["documento_id"] == d["id"]]
        if not deste:
            continue
        linhas = [d["nome_arquivo"] or "Documento sem nome"]
        for tipo, titulo in (("provento", "Proventos"), ("desconto", "Descontos")):
            grupo = [i for i in deste
                     if (i["tipo"] == "provento") == (tipo == "provento")]
            if not grupo:
                continue
            linhas.append(titulo + ":")
            for i in grupo:
                codigo = i.get("rubrica_codigo")
                linhas.append("%s%s, %s" % (
                    codigo + " " if codigo else "", i["descricao"],
                    regras.formatar_moeda(i["valor"])))
        blocos.append("\n".join(linhas))
    return "\n\n".join(blocos)
