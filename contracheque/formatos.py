"""Leitura e escrita de datas, meses e números como se digita no Brasil."""
import calendar
import datetime
import math
import re

MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro")


def ler_numero(texto):
    """"1.234,50", "12,5", "12.50", "1.234" -> float. Vazio vale None; texto
    que não é número levanta ValueError."""
    t = (texto or "").replace("R$", "").replace(" ", "").strip()
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    valor = float(t)
    if not math.isfinite(valor):
        raise ValueError(texto)
    return valor


def texto_numero(valor, casas=2):
    """12.5 -> "12,50"; None -> ""."""
    if valor is None:
        return ""
    return ("%.*f" % (casas, valor)).replace(".", ",")


def ler_data(texto):
    """25/10/2026, 25/10/26, 25102026 ou 251026 -> "2026-10-25". Vazio vale None;
    data que não existe levanta ValueError."""
    if not (texto or "").strip():
        return None
    numeros = re.sub(r"\D", "", texto)
    if len(numeros) == 6:
        numeros = numeros[:4] + "20" + numeros[4:]
    if len(numeros) != 8:
        raise ValueError(texto)
    return datetime.datetime.strptime(numeros, "%d%m%Y").date().isoformat()


def texto_data(iso):
    if not iso:
        return ""
    p = iso[:10].split("-")
    return "/".join(reversed(p)) if len(p) == 3 else iso


def ler_mes(texto):
    """"11/2026", "112026", "2026-11" -> "2026-11-01" (a data que o servidor
    guarda). Vazio vale None; inválido levanta ValueError."""
    t = (texto or "").strip()
    if not t:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})(-\d{1,2})?", t)
    if m:
        ano, mes = int(m.group(1)), int(m.group(2))
    else:
        numeros = re.sub(r"\D", "", t)
        if len(numeros) == 5:
            numeros = "0" + numeros
        if len(numeros) == 4:           # mmaa
            numeros = numeros[:2] + "20" + numeros[2:]
        if len(numeros) != 6:
            raise ValueError(texto)
        mes, ano = int(numeros[:2]), int(numeros[2:])
    if not 1 <= mes <= 12 or not 1900 <= ano <= 2200:
        raise ValueError(texto)
    return "%04d-%02d-01" % (ano, mes)


def texto_mes(iso):
    """"2026-11-01" -> "11/2026"."""
    return "%s/%s" % (iso[5:7], iso[:4]) if iso else ""


def mes_por_extenso(iso):
    return "%s de %s" % (MESES[int(iso[5:7]) - 1], iso[:4])


def somar_meses(iso, n):
    total = int(iso[:4]) * 12 + int(iso[5:7]) - 1 + n
    return "%04d-%02d-01" % (total // 12, total % 12 + 1)


def mes_atual():
    return datetime.date.today().replace(day=1).isoformat()


DIAS_DA_SEMANA = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
                  "sexta-feira", "sábado", "domingo")


def data_por_extenso(iso):
    """"2026-10-31" -> "31 de outubro de 2026, sábado"."""
    data = datetime.date.fromisoformat(iso)
    return "%d de %s de %d, %s" % (data.day, MESES[data.month - 1], data.year,
                                   DIAS_DA_SEMANA[data.weekday()])


def formatar_digitacao(texto):
    """O que está sendo digitado, com as barras nos lugares: "2510" vira "25/10/"."""
    numeros = re.sub(r"\D", "", texto)[:8]
    saida = numeros[:2]
    if len(numeros) >= 2:
        saida += "/" + numeros[2:4]
    if len(numeros) >= 4:
        saida += "/" + numeros[4:]
    return saida


def avancar_meses(iso, meses):
    """Mantém o dia quando possível; senão, o último dia do mês de destino."""
    ano, mes, dia = (int(p) for p in iso[:10].split("-"))
    total = ano * 12 + (mes - 1) + meses
    ano, mes = total // 12, total % 12 + 1
    return "%04d-%02d-%02d" % (ano, mes, min(dia, calendar.monthrange(ano, mes)[1]))


def rolar_data(iso, parte, passo):
    """Parte 0 é o dia, 1 é o mês e 2 é o ano."""
    if parte == 0:
        return (datetime.date.fromisoformat(iso)
                + datetime.timedelta(days=passo)).isoformat()
    return avancar_meses(iso, passo if parte == 1 else passo * 12)
