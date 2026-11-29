"""Preferências da pessoa, em JSON na pasta de dados."""
import json
import logging
import os

from contracheque import config

log = logging.getLogger("contracheque.preferencias")


def _caminho():
    return os.path.join(config.pasta_dados(), "preferencias.json")


def _ler():
    try:
        with open(_caminho(), encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log.warning("preferências ilegíveis: %r", e)
        return {}


def ler_atualizacao_ignorada():
    return str(_ler().get("atualizacao_ignorada") or "")


def salvar_atualizacao_ignorada(versao):
    dados = _ler()
    dados["atualizacao_ignorada"] = versao
    temporario = _caminho() + ".tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.replace(temporario, _caminho())
