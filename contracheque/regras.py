"""Regras de cálculo, sem interface: as mesmas do site.

Seguem tabelaVigente, calcularProgressivo, valorParametro,
calcularValorEventoRecorrente, atualizarCalculoAutomatico e atualizarResumoMes
do index.html do repositório contracheque. Mudou lá, tem de mudar aqui (e no
Android).
"""
from dataclasses import dataclass
import datetime
import math

# Constantes da redução mensal do IRRF (Lei 15.270/2025), fixas no site.
REDUCAO_FIXA = 978.62
REDUCAO_COEF = 0.133145


def arredondar(valor):
    """Math.round(x * 100) / 100 do JavaScript (meio para cima)."""
    return math.floor(valor * 100 + 0.5) / 100


def tabela_vigente(tabelas, tipo, data_ref):
    """Faixas do `tipo` cuja vigência mais recente já começou em `data_ref`
    (datas ISO aaaa-mm-dd), em ordem de faixa."""
    cand = [t for t in tabelas
            if t["tipo"] == tipo and t["vigencia_inicio"] <= data_ref]
    if not cand:
        return []
    mais_recente = max(t["vigencia_inicio"] for t in cand)
    return sorted((t for t in cand if t["vigencia_inicio"] == mais_recente),
                  key=lambda t: t["faixa_ordem"])


@dataclass
class Progressivo:
    valor: float
    faixa_ordem: int | None
    aliquota: float | None


def calcular_progressivo(base, faixas):
    """(base x alíquota da faixa) - parcela a deduzir, nunca negativo."""
    if not faixas:
        return Progressivo(0.0, None, None)
    achada = None
    for f in faixas:
        ate = f.get("valor_ate")
        if base >= f["valor_de"] and (ate is None or base <= ate):
            achada = f
            break
    if achada is None:
        achada = faixas[-1]
    bruto = base * (achada["aliquota"] / 100) - float(achada.get("parcela_deduzir") or 0)
    return Progressivo(max(0.0, bruto), achada["faixa_ordem"], achada["aliquota"])


def valor_parametro(parametros, chave, padrao=0, data_ref=None):
    """Parâmetro de vigência mais recente já iniciada; se nenhuma, o primeiro
    com a chave; se não houver, `padrao`."""
    ref = data_ref or datetime.date.today().isoformat()
    cand = sorted((p for p in parametros
                   if p["chave"] == chave and p["vigencia_inicio"] <= ref),
                  key=lambda p: p["vigencia_inicio"], reverse=True)
    if cand:
        return float(cand[0]["valor"])
    for p in parametros:
        if p["chave"] == chave:
            return float(p["valor"])
    return padrao


def valor_evento_recorrente(rubrica, quantidade, salario, parametros, data_ref=None):
    """Valor automático de uma rubrica recorrente, ou None se não se aplica."""
    if not rubrica or not rubrica.get("lancamento_recorrente") or not quantidade:
        return None
    qtd = float(quantidade)
    unidade = rubrica.get("unidade_calculo")
    if unidade == "valor_fixo_evento":
        unit = valor_parametro(parametros, "valor_evento_" + rubrica["codigo"], None, data_ref)
        return unit * qtd if unit is not None else None
    if unidade == "salario_por_dia":
        if salario is None:
            return None
        return salario / valor_parametro(parametros, "dias_mes_referencia", 30, data_ref) * qtd
    if unidade == "salario_por_hora":
        if salario is None:
            return None
        return salario / valor_parametro(parametros, "carga_horaria_mensal", 220, data_ref) * qtd
    return None


# Dias que saem dos dias trabalhados: atestado e férias lançados com quantidade
CATEGORIAS_AUSENCIA = ("atestado_afastamento", "ferias")


def dias_ausentes(lancamentos, rubricas):
    """Soma dos dias de atestado e de férias do mês: lançamentos de rubricas
    recorrentes dessas categorias, pela quantidade."""
    por_codigo = {r["codigo"]: r for r in rubricas}
    total = 0.0
    for l in lancamentos:
        rub = por_codigo.get(l.get("rubrica_codigo"))
        if (rub and rub.get("lancamento_recorrente")
                and rub.get("categoria") in CATEGORIAS_AUSENCIA):
            total += float(l.get("quantidade") or 0)
    return total


def rubrica_dias_trabalhados(rubricas):
    """A rubrica de salário que calcula por dia (10Z3), ou None se ainda não
    foi configurada como recorrente 'Salário-base ÷ dias do mês'."""
    return next((r for r in rubricas
                 if r.get("categoria") == "salario_base"
                 and r.get("lancamento_recorrente")
                 and r.get("unidade_calculo") == "salario_por_dia"), None)


def dias_trabalhados(lancamentos, rubricas, parametros, data_ref=None):
    """Dias do mês de referência menos atestados e férias (nunca negativo)."""
    dias_mes = valor_parametro(parametros, "dias_mes_referencia", 30, data_ref)
    return max(0.0, dias_mes - dias_ausentes(lancamentos, rubricas))


def ajuste_dias_trabalhados(mes, lancamentos, rubricas, parametros, salario):
    """Dados do lançamento de dias trabalhados do mês, recalculados, prontos
    para gravar (inclui o `id` se o lançamento já existe); None se não se
    aplica (rubrica não configurada ou salário não cadastrado)."""
    rub = rubrica_dias_trabalhados(rubricas)
    if rub is None or salario is None:
        return None
    dias = dias_trabalhados(lancamentos, rubricas, parametros, mes)
    valor = valor_evento_recorrente(rub, dias, salario, parametros, mes)
    dados = dict(mes_referencia=mes, rubrica_codigo=rub["codigo"],
                 descricao="Dias trabalhados", quantidade=dias,
                 valor_calculado=arredondar(valor) if valor is not None else None)
    atual = next((l for l in lancamentos
                  if l.get("rubrica_codigo") == rub["codigo"]), None)
    if atual:
        if (float(atual.get("quantidade") or 0) == dias
                and atual.get("valor_calculado") == dados["valor_calculado"]):
            return None
        dados["id"] = atual["id"]
        dados["descricao"] = atual.get("descricao") or dados["descricao"]
    return dados


@dataclass
class CalculoAutomatico:
    base_bruta: float
    inss: float | None = None
    faixa_inss: tuple | None = None      # (ordem, alíquota)
    base_irrf: float | None = None
    irrf: float | None = None
    faixa_irrf: float | None = None
    salario_minimo: float | None = None
    percentual_insalubridade: float | None = None
    insalubridade: float | None = None
    observacao: str = ""


def calcular_automatico(salario, lancamentos, rubricas, tabelas, parametros, hoje=None):
    """INSS, IRRF e insalubridade do mês. `salario` é o valor do salário-base
    atual (None se não cadastrado). Proventos entram na base; lançamento de
    rubrica de desconto não."""
    if salario is None:
        return CalculoAutomatico(
            0.0, observacao="Cadastre o salário-base em Configurações para ver o cálculo automático.")
    hoje = hoje or datetime.date.today().isoformat()
    por_codigo = {r["codigo"]: r for r in rubricas}
    proventos = 0.0
    for l in lancamentos:
        if l.get("valor_calculado") is None:
            continue
        rub = por_codigo.get(l.get("rubrica_codigo"))
        if rub and rub.get("categoria") == "saldo_devedor":
            continue  # saldo devedor não é remuneração: fora da base tributável
        if rub is None or rub["tipo"] == "provento":
            proventos += float(l["valor_calculado"])
    base = float(salario) + proventos

    faixas_inss = tabela_vigente(tabelas, "INSS", hoje)
    faixas_irrf = tabela_vigente(tabelas, "IRRF", hoje)
    if not faixas_inss or not faixas_irrf:
        return CalculoAutomatico(
            base, observacao="Tabelas de INSS/IRRF ainda não cadastradas para a competência atual.")

    inss = calcular_progressivo(base, faixas_inss)
    dependentes = 0
    ded_dep = valor_parametro(parametros, "irrf_dependente_deducao", 0) * dependentes
    simplificado = valor_parametro(parametros, "irrf_desconto_simplificado", 0)
    base_legal = base - inss.valor - ded_dep
    base_simpl = base - simplificado
    base_irrf = max(0.0, min(base_legal, base_simpl))
    irrf_bruto = calcular_progressivo(base_irrf, faixas_irrf)

    teto_isencao = valor_parametro(parametros, "irrf_teto_isencao_lei15270", 5000)
    teto_reducao = valor_parametro(parametros, "irrf_teto_reducao_lei15270", 7350)
    reducao = 0.0
    if base <= teto_isencao:
        reducao = irrf_bruto.valor
    elif base <= teto_reducao:
        reducao = max(0.0, REDUCAO_FIXA - REDUCAO_COEF * base)
    irrf = max(0.0, irrf_bruto.valor - reducao)

    r = CalculoAutomatico(base, inss.valor, (inss.faixa_ordem, inss.aliquota),
                          base_irrf, irrf, irrf_bruto.aliquota)
    r.observacao = (
        "IRRF zerado pela redução mensal (Lei 15.270/2025), pois a base bruta está até R$ 5.000,00."
        if irrf == 0 and base <= teto_isencao else
        "Cálculo estimado pela fórmula simplificada, com a redução mensal aplicável já descontada quando o caso.")

    sm = valor_parametro(parametros, "salario_minimo", 0)
    if sm > 0:
        pct = valor_parametro(parametros, "insalubridade", 0)
        r.salario_minimo, r.percentual_insalubridade = sm, pct
        r.insalubridade = sm * (pct / 100)
    return r


def resumo_mes(lancamentos, rubricas):
    """(proventos, descontos, líquido) dos lançamentos com valor."""
    por_codigo = {r["codigo"]: r for r in rubricas}
    prov = desc = 0.0
    for l in lancamentos:
        if l.get("valor_calculado") is None:
            continue
        rub = por_codigo.get(l.get("rubrica_codigo"))
        if rub is not None and rub["tipo"] == "desconto":
            desc += float(l["valor_calculado"])
        else:
            prov += float(l["valor_calculado"])
    return prov, desc, prov - desc


def formatar_moeda(valor):
    s = f"{abs(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if valor < 0 else "") + "R$ " + s
