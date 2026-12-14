from contracheque import regras

INSS = [
    dict(tipo="INSS", vigencia_inicio="2026-01-01", faixa_ordem=1, valor_de=0, valor_ate=1000, aliquota=10, parcela_deduzir=0),
    dict(tipo="INSS", vigencia_inicio="2026-01-01", faixa_ordem=2, valor_de=1000.01, valor_ate=None, aliquota=20, parcela_deduzir=100),
    dict(tipo="INSS", vigencia_inicio="2025-01-01", faixa_ordem=1, valor_de=0, valor_ate=None, aliquota=5, parcela_deduzir=0),
]
IRRF = [dict(tipo="IRRF", vigencia_inicio="2026-01-01", faixa_ordem=1, valor_de=0, valor_ate=None, aliquota=10, parcela_deduzir=0)]
PARAMS = [
    dict(chave="salario_minimo", vigencia_inicio="2025-01-01", valor=1500),
    dict(chave="salario_minimo", vigencia_inicio="2026-01-01", valor=1600),
    dict(chave="insalubridade", vigencia_inicio="2026-01-01", valor=20),
    dict(chave="irrf_desconto_simplificado", vigencia_inicio="2026-01-01", valor=0),
]


def test_tabela_vigente_pega_a_vigencia_mais_recente_iniciada():
    f = regras.tabela_vigente(INSS, "INSS", "2026-06-01")
    assert [x["faixa_ordem"] for x in f] == [1, 2]
    assert regras.tabela_vigente(INSS, "INSS", "2025-06-01")[0]["aliquota"] == 5
    assert regras.tabela_vigente(INSS, "INSS", "2024-01-01") == []


def test_progressivo_formula_simplificada():
    f = regras.tabela_vigente(INSS, "INSS", "2026-06-01")
    r = regras.calcular_progressivo(2000, f)
    assert (r.valor, r.faixa_ordem) == (300.0, 2)
    assert regras.calcular_progressivo(500, f).valor == 50.0


def test_parametro_usa_vigencia_mais_recente():
    assert regras.valor_parametro(PARAMS, "salario_minimo", 0, "2026-06-01") == 1600
    assert regras.valor_parametro(PARAMS, "salario_minimo", 0, "2025-06-01") == 1500
    assert regras.valor_parametro(PARAMS, "salario_minimo", 0, "2024-01-01") == 1500  # cai no primeiro
    assert regras.valor_parametro(PARAMS, "x", 7) == 7


def test_evento_recorrente():
    rub = dict(codigo="HE", lancamento_recorrente=True, unidade_calculo="salario_por_hora")
    assert regras.valor_evento_recorrente(rub, 10, 2200, [], "2026-06-01") == 100.0
    rub["unidade_calculo"] = "salario_por_dia"
    assert regras.valor_evento_recorrente(rub, 3, 3000, [], "2026-06-01") == 300.0
    rub["unidade_calculo"] = "valor_fixo_evento"
    assert regras.valor_evento_recorrente(rub, 2, 3000, [], "2026-06-01") is None
    p = [dict(chave="valor_evento_HE", vigencia_inicio="2026-01-01", valor=50)]
    assert regras.valor_evento_recorrente(rub, 2, 3000, p, "2026-06-01") == 100.0
    assert regras.valor_evento_recorrente(rub, 0, 3000, p) is None


def test_calculo_automatico_sem_salario_e_sem_tabelas():
    assert "Cadastre o salário-base" in regras.calcular_automatico(None, [], [], INSS, PARAMS).observacao
    assert "ainda não cadastradas" in regras.calcular_automatico(3000, [], [], [], PARAMS).observacao


def test_calculo_automatico_completo_e_isencao():
    rubricas = [dict(codigo="P", tipo="provento"), dict(codigo="D", tipo="desconto")]
    lanc = [dict(rubrica_codigo="P", valor_calculado=500), dict(rubrica_codigo="D", valor_calculado=900),
            dict(rubrica_codigo=None, valor_calculado=100), dict(rubrica_codigo="P", valor_calculado=None)]
    r = regras.calcular_automatico(3000, lanc, rubricas, INSS + IRRF, PARAMS, "2026-06-01")
    assert r.base_bruta == 3600  # desconto fora da base
    assert r.inss == 3600 * 0.2 - 100
    assert r.irrf == 0 and "Lei 15.270" in r.observacao  # base <= 5000
    assert r.salario_minimo == 1600 and r.insalubridade == 320


def test_saldo_devedor_fica_fora_da_base_tributavel():
    rubricas = [dict(codigo="P", tipo="provento", categoria="salario_base"),
                dict(codigo="S", tipo="provento", categoria="saldo_devedor")]
    lanc = [dict(rubrica_codigo="P", valor_calculado=500),
            dict(rubrica_codigo="S", valor_calculado=5000)]
    r = regras.calcular_automatico(3000, lanc, rubricas, INSS + IRRF, PARAMS, "2026-06-01")
    assert r.base_bruta == 3500
    # o resumo do mês (conferência com o oficial) continua somando tudo
    assert regras.resumo_mes(lanc, rubricas)[0] == 5500


def test_reducao_parcial_acima_do_teto_de_isencao():
    r = regras.calcular_automatico(6000, [], [], INSS + IRRF, PARAMS, "2026-06-01")
    base_irrf = 6000 - (6000 * 0.2 - 100)
    bruto = base_irrf * 0.10
    esperado = max(0.0, bruto - max(0.0, 978.62 - 0.133145 * 6000))
    assert abs(r.irrf - esperado) < 1e-9


def test_resumo_e_moeda():
    rub = [dict(codigo="D", tipo="desconto")]
    p, d, l = regras.resumo_mes([dict(rubrica_codigo="D", valor_calculado=10),
                                 dict(rubrica_codigo=None, valor_calculado=100)], rub)
    assert (p, d, l) == (100, 10, 90)
    assert regras.formatar_moeda(1234.5) == "R$ 1.234,50"
    assert regras.arredondar(2.675) in (2.67, 2.68)


RUB_DIAS = [
    dict(codigo="10Z3", tipo="provento", categoria="salario_base",
         lancamento_recorrente=True, unidade_calculo="salario_por_dia"),
    dict(codigo="2B05", tipo="provento", categoria="atestado_afastamento",
         lancamento_recorrente=True, unidade_calculo="salario_por_dia"),
    dict(codigo="MC03", tipo="provento", categoria="ferias",
         lancamento_recorrente=True, unidade_calculo="sem_calculo"),
    dict(codigo="MZ00", tipo="provento", categoria="ferias",
         lancamento_recorrente=False, unidade_calculo=None),
]


def test_dias_trabalhados_descontam_atestado_e_ferias():
    lancs = [dict(rubrica_codigo="2B05", quantidade=1),
             dict(rubrica_codigo="MC03", quantidade=10),
             dict(rubrica_codigo="MZ00", quantidade=10, valor_calculado=500)]
    assert regras.dias_ausentes(lancs, RUB_DIAS) == 11
    assert regras.dias_trabalhados(lancs, RUB_DIAS, []) == 19
    # nunca negativo
    assert regras.dias_trabalhados([dict(rubrica_codigo="MC03", quantidade=40)],
                                   RUB_DIAS, []) == 0


def test_ajuste_cria_e_atualiza_dias_trabalhados():
    mes = "2026-12-01"
    lancs = [dict(id="a", rubrica_codigo="2B05", quantidade=1)]
    novo = regras.ajuste_dias_trabalhados(mes, lancs, RUB_DIAS, [], 3643.20)
    assert novo["quantidade"] == 29 and novo["valor_calculado"] == 3521.76
    assert "id" not in novo and novo["rubrica_codigo"] == "10Z3"
    lancs.append(dict(id="b", rubrica_codigo="10Z3", descricao="dias trabalhados",
                      quantidade=29, valor_calculado=3521.76))
    assert regras.ajuste_dias_trabalhados(mes, lancs, RUB_DIAS, [], 3643.20) is None
    lancs[0]["quantidade"] = 2
    atual = regras.ajuste_dias_trabalhados(mes, lancs, RUB_DIAS, [], 3643.20)
    assert atual["id"] == "b" and atual["quantidade"] == 28
    assert atual["descricao"] == "dias trabalhados"


def test_ajuste_nao_se_aplica_sem_configuracao_ou_salario():
    sem = [dict(RUB_DIAS[0], lancamento_recorrente=False)] + RUB_DIAS[1:]
    assert regras.ajuste_dias_trabalhados("2026-12-01", [], sem, [], 3000) is None
    assert regras.ajuste_dias_trabalhados("2026-12-01", [], RUB_DIAS, [], None) is None
