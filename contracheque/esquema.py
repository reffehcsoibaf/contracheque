"""As tabelas do servidor que o programa espelha, conferidas no Supabase em
29/11/2026. Todas têm RLS por user_id; as chaves primárias são uuid, então o
programa pode criar linhas sozinho, sem internet, com o id já definitivo."""

NUMERO, TEXTO, BOOL = "REAL", "TEXT", "INTEGER"

# nome -> (chave primária, {coluna: tipo local}, coluna de ordenação)
TABELAS = {
    "contracheque_salario_base": ("id", {
        "id": TEXTO, "valor": NUMERO, "vigencia_inicio": TEXTO,
        "observacao": TEXTO, "created_at": TEXTO}, "vigencia_inicio"),
    "contracheque_parametros_calculo": ("id", {
        "id": TEXTO, "chave": TEXTO, "descricao": TEXTO, "tipo_valor": TEXTO,
        "valor": NUMERO, "vigencia_inicio": TEXTO, "created_at": TEXTO},
        "chave"),
    "contracheque_tabelas_oficiais": ("id", {
        "id": TEXTO, "tipo": TEXTO, "vigencia_inicio": TEXTO,
        "faixa_ordem": NUMERO, "valor_de": NUMERO, "valor_ate": NUMERO,
        "aliquota": NUMERO, "parcela_deduzir": NUMERO, "fonte": TEXTO,
        "created_at": TEXTO}, "vigencia_inicio"),
    "contracheque_rubricas_catalogo": ("id", {
        "id": TEXTO, "codigo": TEXTO, "descricao": TEXTO, "tipo": TEXTO,
        "regra_calculo": TEXTO, "ativo": BOOL, "origem": TEXTO,
        "created_at": TEXTO, "categoria": TEXTO, "lancamento_recorrente": BOOL,
        "unidade_calculo": TEXTO}, "codigo"),
    "contracheque_lancamentos_mes": ("id", {
        "id": TEXTO, "mes_referencia": TEXTO, "rubrica_codigo": TEXTO,
        "descricao": TEXTO, "quantidade": NUMERO, "valor_calculado": NUMERO,
        "observacoes": TEXTO, "created_at": TEXTO, "updated_at": TEXTO,
        "data_evento": TEXTO}, "mes_referencia"),
    "contracheque_documentos_oficiais": ("id", {
        "id": TEXTO, "mes_referencia": TEXTO, "nome_arquivo": TEXTO,
        "storage_path": TEXTO, "status_extracao": TEXTO,
        "total_proventos": NUMERO, "total_descontos": NUMERO,
        "pagamento_liquido": NUMERO, "criado_em": TEXTO,
        "data_pagamento": TEXTO, "nome_empregador": TEXTO,
        "nome_funcionario": TEXTO, "financeiro_lancamento_id": NUMERO,
        "financeiro_exportado_em": TEXTO}, "mes_referencia"),
    "contracheque_itens_oficiais": ("id", {
        "id": TEXTO, "documento_id": TEXTO, "rubrica_codigo": TEXTO,
        "descricao": TEXTO, "tipo": TEXTO, "quantidade": NUMERO,
        "valor": NUMERO, "rubrica_desconhecida": BOOL, "created_at": TEXTO},
        "created_at"),
    "contracheque_divergencias": ("id", {
        "id": TEXTO, "documento_id": TEXTO, "rubrica_codigo": TEXTO,
        "descricao": TEXTO, "valor_calculado": NUMERO, "valor_oficial": NUMERO,
        "diferenca": NUMERO, "status": TEXTO, "created_at": TEXTO},
        "created_at"),
    "contracheque_meses_confirmados": ("id", {
        "id": TEXTO, "mes_referencia": TEXTO, "confirmado_em": TEXTO},
        "mes_referencia"),
    "contracheque_categoria_mapa": ("id", {
        "id": TEXTO, "categoria_contracheque": TEXTO,
        "categoria_financeiro": TEXTO, "created_at": TEXTO},
        "categoria_contracheque"),
    "contracheque_config_exportacao": ("user_id", {
        "user_id": TEXTO, "credor_padrao": TEXTO, "devedor_padrao": TEXTO,
        "banco_padrao": TEXTO, "created_at": TEXTO, "updated_at": TEXTO},
        "user_id"),
}

# Colunas que o servidor preenche sozinho; não vão no envio
SO_SERVIDOR = ("created_at", "criado_em")


def curto(tabela):
    """'contracheque_salario_base' -> 'salario_base'."""
    return tabela[len("contracheque_"):]
