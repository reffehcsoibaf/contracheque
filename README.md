# Contracheque para Windows

Programa nativo para Windows, feito para uso com leitor de tela, ligado ao mesmo
Supabase do site. Funciona sem internet: tudo é gravado no computador e enviado
quando a conexão volta. A leitura do PDF oficial por inteligência artificial usa o
Worker do site (`/api/ler-contracheque`), então nenhuma chave de IA fica no programa.

Este código fica no ramo `windows`, separado do site, que é publicado a partir do
ramo `main`. As regras de cálculo seguem as do `index.html` do site; quando uma
mudar lá, precisa mudar aqui também (`contracheque/regras.py`).

## Rodar

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
iniciar.bat
```

Antes do primeiro login, o endereço `http://127.0.0.1:53918/callback` precisa estar
em Authentication, URL Configuration, Redirect URLs, no Supabase.

## Testar

```
venv\Scripts\python -m pytest testes
venv\Scripts\python testes\rodar_oculto.py venv\Scripts\python.exe testes\ui_janela.py
```

O segundo roda as janelas numa área de trabalho oculta do Windows: nada aparece na
tela, nem toca som.

## Publicar

```
venv\Scripts\python ferramentas\empacotar.py
venv\Scripts\python ferramentas\publicar.py
venv\Scripts\python ferramentas\publicar.py --publicar
```

O primeiro gera em `lancamento/` o instalador, o zip que o atualizador baixa e o
SHA-256, e confere os executáveis sem abrir janela. O segundo só monta as notas. O
terceiro cria a Release, com a tag no ramo `windows`, o que não muda o site. A versão
fica em `contracheque/__init__.py`, no formato ano.mes.dia.dígito, e precisa de uma
seção em `contracheque/novidades.txt`. Antes, conferir com `gh release list` se já
saiu release no dia.
