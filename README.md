# Telegram Combo Maker

Conjunto de dois scripts Python em linha de comandos (CLI) para **capturar mensagens de grupos e canais do Telegram em tempo real** e, em seguida, **extrair, deduplicar e categorizar credenciais, endereços MAC e servidores/DNS com geolocalização** a partir dos ficheiros gerados.

## Estrutura do projeto

```text
Telegram Combo Maker/
├── De_Olho.py                        # Monitorização passiva em tempo real via Telethon
└── mensagens_telegram/
    ├── 01 Extrai tudo_Windows.py       # Parser em lote (M3U, blocos, MACs e Geo-DNS)
    └── DADOS/                          # Pasta de saída dos ficheiros extraídos

```

## O que cada ficheiro faz

* **`De_Olho.py`** — Cliente passivo assíncrono baseado em `telethon` (com auto-instalação via `pip` se faltar):


* Gere credenciais da API (`api_id` / `api_hash`) em `config_telegram.json` e mantém a sessão `minha_sessao_telegram`.


* Ignora mensagens privadas e regista novas mensagens de grupos/canais em `mensagens_telegram/<grupo>.txt` (com *lock* assíncrono, sanitização de nomes e *retry* para `database is locked` do SQLite).


* Apresenta um painel ANSI cyberpunk com *spinner*, contadores por grupo e recuperação automática com *backoff* em caso de `FloodWaitError` ou falhas.




* **`mensagens_telegram/01 Extrai tudo_Windows.py`** — Extrator em lote v3.5 com interface `rich` (com auto-instalação se faltar):


* Lê ficheiros `.txt`, `.html` e `.htm` da pasta do script (excluindo os próprios ficheiros de saída) e normaliza entidades HTML e Unicode (`NFKC`).


* Extrai credenciais no formato `user:pass` a partir de URLs M3U (`username=...&password=...`) e de blocos de texto/HTML (suportando variantes decorativas, `➤`, `➩`, `->`, `=>`, `:` e `=`).


* Recolhe endereços MAC normalizados para `AA:BB:CC:DD:EE:FF`.


* Isola servidores/DNS (preservando caminhos como `/c/`, `/stalker_portal`, `/ministra` e `/mag`) e consulta Geo-DNS em paralelo (`ThreadPoolExecutor`, 10 *workers*, cache em memória) via `ip-api.com` com *fallback* para `ipwho.is`.


* Grava resultados deduplicados em `DADOS/` com *timestamp*: `Credenciais M3U extrat <data>.txt`, `MAC extrat <data>.txt` e `DNS_<data>.txt` (agrupado por continente e país).





## Fluxo de utilização

1. Executar `De_Olho.py` para recolher mensagens dos grupos/canais para `mensagens_telegram/`.


2. Executar `mensagens_telegram/01 Extrai tudo_Windows.py` para processar os `.txt`/`.html` recolhidos e gerar os ficheiros finais em `mensagens_telegram/DADOS/`.



## Notas técnicas e limitações

* **`De_Olho.py` vs. `01 Extrai tudo_Windows.py`:** o primeiro escreve os `.txt` em `OUTPUT_DIR = Path("mensagens_telegram")` relativo ao diretório de trabalho atual, enquanto o segundo lê a partir de `os.path.dirname(os.path.abspath(__file__))` (a própria pasta `mensagens_telegram`).


* **Dependências de rede e APIs:** `De_Olho.py` usa sessão de utilizador do Telegram (sujeita a limites/termos da plataforma) e `01 Extrai tudo_Windows.py` depende de resolução DNS e APIs externas de geolocalização de IP (`ip-api.com` / `ipwho.is`).


* **Segurança de credenciais:** `config_telegram.json` guarda `api_id` e `api_hash` em texto simples e os ficheiros em `DADOS/` contêm credenciais/dados sensíveis, pelo que não devem ser versionados publicamente.
