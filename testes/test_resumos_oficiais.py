from contracheque import resumos


def test_itens_oficiais_nome_e_tipo_uma_vez_so():
    docs = [dict(id="d1", nome_arquivo="Payslip_2026-08-31.pdf")]
    itens = [
        dict(documento_id="d1", rubrica_codigo="001", descricao="Salário",
             tipo="provento", valor=3000),
        dict(documento_id="d1", rubrica_codigo="7902",
             descricao="Mensalidade cooperativa", tipo="desconto", valor=20),
        dict(documento_id="d1", rubrica_codigo=None, descricao="INSS",
             tipo="desconto", valor=300),
        dict(documento_id="outro", rubrica_codigo="9", descricao="x",
             tipo="desconto", valor=1)]
    texto = resumos.texto_itens_oficiais(docs, itens)
    assert texto.count("Payslip_2026-08-31.pdf") == 1
    assert texto.count("Descontos:") == 1 and texto.count("Proventos:") == 1
    assert "desconto," not in texto
    assert "7902 Mensalidade cooperativa, R$ 20,00" in texto
    assert "\nINSS, R$ 300,00" in texto and "x," not in texto


def test_itens_oficiais_sem_documento_ou_sem_itens():
    assert "Nenhum documento" in resumos.texto_itens_oficiais([], [])
    docs = [dict(id="d1", nome_arquivo="a.pdf")]
    assert "sem itens" in resumos.texto_itens_oficiais(docs, [])
