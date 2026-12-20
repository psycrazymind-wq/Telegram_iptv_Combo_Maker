import asyncio
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time

try:
    from telethon import TelegramClient, events
    from telethon.errors import FloodWaitError
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "telethon"])
    from telethon import TelegramClient, events
    from telethon.errors import FloodWaitError

SESSION_NAME = "minha_sessao_telegram"
CONFIG_FILE = Path("config_telegram.json")
OUTPUT_DIR = Path("mensagens_telegram")

REINICIO_BASE_SEGUNDOS = 45
REINICIO_MAX_SEGUNDOS = 300
MARGEM_FLOOD_SEGUNDOS = 10
INTERVALO_SPINNER_SEGUNDOS = 1.5

# Paleta Cyberpunk (ANSI)
RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
CYAN = "\033[38;5;51m"
PINK = "\033[38;5;205m"
PURPLE = "\033[38;5;135m"
GREEN = "\033[38;5;48m"
YELLOW = "\033[38;5;220m"
RED = "\033[38;5;197m"

FRAMES_SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


def habilitar_ansi_windows() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass


def limpar_ecra() -> None:
    if sys.platform == "win32":
        os.system("cls")
    else:
        sys.stdout.write("\x1b[2J\x1b[3J\x1b[H")
        sys.stdout.flush()


def limpar_linha_atual() -> None:
    sys.stdout.write("\x1b[2K\r")
    sys.stdout.flush()


def cortar_texto_visivel(texto: str, max_chars: int) -> str:
    if max_chars <= 1:
        return ""
    if len(texto) <= max_chars:
        return texto
    return texto[: max_chars - 1].rstrip() + "…"


def sanitizar_nome_ficheiro(nome: str) -> str:
    nome_limpo = re.sub(r'[\\/:*?"<>|]+', "_", nome).strip()
    return nome_limpo or "grupo_sem_nome"


def obter_nome_remetente(remetente, nome_fallback: str, sender_id) -> str:
    if not remetente:
        return nome_fallback
    username = getattr(remetente, "username", None)
    if username:
        return f"@{username}"
    nome_completo = " ".join(
        filter(
            None,
            [
                getattr(remetente, "first_name", None),
                getattr(remetente, "last_name", None),
            ],
        )
    )
    return nome_completo or str(sender_id)


def pedir_credenciais_api() -> tuple[int, str]:
    while True:
        api_id_raw = input(f"{CYAN}▶ api_id {DIM}(numero){RESET}{CYAN}: {RESET}").strip()
        api_hash = input(f"{PINK}▶ api_hash: {RESET}").strip()

        if api_id_raw.isdigit() and len(api_hash) >= 10:
            return int(api_id_raw), api_hash

        print(f"{RED}✖ Credenciais invalidas. Verifica o api_id e o api_hash.{RESET}\n")


def carregar_ou_pedir_api() -> tuple[int, str]:
    if CONFIG_FILE.exists():
        try:
            dados = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            api_id = int(dados.get("api_id", 0))
            api_hash = str(dados.get("api_hash", "")).strip()
            if api_id > 0 and len(api_hash) >= 10:
                return api_id, api_hash
        except Exception:
            pass

    api_id, api_hash = pedir_credenciais_api()
    CONFIG_FILE.write_text(
        json.dumps({"api_id": api_id, "api_hash": api_hash}, indent=2),
        encoding="utf-8",
    )
    return api_id, api_hash


def configurar_timeout_sqlite(client: TelegramClient, timeout: float = 30.0) -> None:
    session = getattr(client, "session", None)
    conn = getattr(session, "_conn", None)
    if conn is None:
        return

    try:
        conn.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)};")
    except Exception:
        pass


async def chamar_com_retry_sqlite(coro_factory, tentativas: int = 8, atraso: float = 0.35):
    for tentativa in range(tentativas):
        try:
            return await coro_factory()
        except sqlite3.OperationalError as exc:
            if "database is locked" in str(exc).lower() and tentativa < tentativas - 1:
                await asyncio.sleep(atraso * (tentativa + 1))
                continue
            raise


def imprimir_resumo_grupos(contadores: Counter[str]) -> None:
    print(f"\n{BOLD}{PINK}┌─ GRUPOS E TOTAL DE MENSAGENS{RESET}")
    for grupo, qtd in sorted(contadores.items(), key=lambda item: (-item[1], item[0].lower())):
        cor_qtd = GREEN if qtd > 0 else DIM
        sufixo = "msg" if qtd == 1 else "msgs"
        print(f"{PINK}│{RESET} {CYAN}{grupo}{RESET} {PURPLE}──▶{RESET} {cor_qtd}{BOLD}{qtd} {sufixo}{RESET}")
    print(f"{BOLD}{PINK}└─ TOTAL GERAL: {CYAN}{sum(contadores.values())}{RESET}\n")


def construir_linhas_painel(
    contadores: Counter[str],
    ultimo_grupo: str | None,
    ultima_hora: str | None,
    passo: int,
) -> list[str]:
    sp = FRAMES_SPINNER[passo % len(FRAMES_SPINNER)]
    total = sum(contadores.values())
    term = shutil.get_terminal_size(fallback=(100, 30))
    max_cols = max(30, term.columns - 4)
    max_linhas = max(6, term.lines - 2)

    cabecalho = (
        f"{CYAN}{BOLD}{sp}{RESET} {GREEN}SAFE-READ{RESET} "
        f"{DIM}|{RESET} {PURPLE}GRUPOS:{RESET} {BOLD}{len(contadores)}{RESET} "
        f"{DIM}|{RESET} {YELLOW}TOTAL:{RESET} {BOLD}{total}{RESET}"
    )
    if ultimo_grupo and ultima_hora:
        cabecalho += f" {DIM}| {ultima_hora} | {cortar_texto_visivel(ultimo_grupo, 20)}{RESET}"

    grupos_ordenados = sorted(
        contadores.items(),
        key=lambda item: (-item[1], item[0].lower()),
    )

    linhas = [cabecalho]
    espaco_grupos = max(1, max_linhas - 2)

    for grupo, qtd in grupos_ordenados[:espaco_grupos]:
        sufixo = "msg" if qtd == 1 else "msgs"
        contagem_str = f"{qtd} {sufixo}"
        marcador = f"{PINK}▶{RESET}" if grupo == ultimo_grupo and qtd > 0 else f"{PINK}│{RESET}"
        cor_qtd = f"{GREEN}{BOLD}" if qtd > 0 else DIM

        # Margem extra para caracteres Unicode largos/emojis no Windows
        largura_nome = max(8, int((max_cols - len(contagem_str) - 12) * 0.8))
        nome_exibido = cortar_texto_visivel(grupo, largura_nome)

        linha = (
            f"{marcador} {cor_qtd}{contagem_str:<8}{RESET} "
            f"{PURPLE}──▶{RESET} "
            f"{CYAN}{BOLD if grupo == ultimo_grupo and qtd > 0 else ''}{nome_exibido}{RESET}"
        )
        linhas.append(linha)

    if len(grupos_ordenados) > espaco_grupos:
        ocultos = len(grupos_ordenados) - espaco_grupos
        linhas.append(f"{DIM}└─ +{ocultos} grupos (aumenta a altura do terminal para ver todos){RESET}")
    else:
        linhas.append(f"{DIM}└─ {len(grupos_ordenados)} grupos monitorizados{RESET}")

    return linhas


def renderizar_painel_limpo(
    contadores: Counter[str],
    estado: dict,
    passo: int,
) -> None:
    linhas = construir_linhas_painel(
        contadores=contadores,
        ultimo_grupo=estado.get("ultimo_grupo"),
        ultima_hora=estado.get("ultima_hora"),
        passo=passo,
    )
    corpo = "\n".join(linhas)
    limpar_ecra()
    sys.stdout.write(corpo)
    sys.stdout.flush()


async def atualizar_painel_periodico(
    contadores: Counter[str],
    estado: dict,
    render_lock: asyncio.Lock,
) -> None:
    passo = 0
    while True:
        await asyncio.sleep(INTERVALO_SPINNER_SEGUNDOS)
        if estado.get("pausado", False):
            continue
        async with render_lock:
            if not estado.get("pausado", False):
                renderizar_painel_limpo(contadores, estado, passo)
                passo += 1


async def executar_sessao(api_id: int, api_hash: str) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(
        SESSION_NAME,
        api_id,
        api_hash,
        connection_retries=3,
        retry_delay=5,
        auto_reconnect=True,
    )
    contadores: Counter[str] = Counter()
    cache_chats: dict[int, str] = {}
    estado = {
        "pausado": True,
        "ultimo_grupo": None,
        "ultima_hora": None,
    }
    painel_task: asyncio.Task | None = None
    file_lock = asyncio.Lock()
    render_lock = asyncio.Lock()

    try:
        await client.start()
        configurar_timeout_sqlite(client, timeout=30.0)

        dialogs = await chamar_com_retry_sqlite(client.get_dialogs)
        for d in dialogs:
            if d.is_group or d.is_channel:
                titulo = getattr(d, "title", None) or getattr(d, "name", None) or f"chat_{d.id}"
                contadores.setdefault(titulo, 0)
                if getattr(d, "entity", None) is not None and getattr(d.entity, "id", None) is not None:
                    cache_chats[int(d.entity.id)] = titulo

        print(f"\n{GREEN}● SESSAO PASSIVA ATIVA{RESET} {DIM}// {len(contadores)} grupos unicos detetados{RESET}")
        print(f"{DIM}  Ficheiros em: {OUTPUT_DIR.resolve()}{RESET}")
        print(f"{DIM}  Ctrl+C para resumo e pausa segura{RESET}\n")

        @client.on(events.NewMessage)
        async def handler(event: events.NewMessage.Event) -> None:
            if event.is_private:
                return

            chat = event.chat
            if chat is None and event.chat_id is not None and int(event.chat_id) in cache_chats:
                nome_grupo = cache_chats[int(event.chat_id)]
            else:
                if chat is None:
                    try:
                        chat = await chamar_com_retry_sqlite(event.get_chat)
                    except FloodWaitError as fw:
                        await asyncio.sleep(fw.seconds + MARGEM_FLOOD_SEGUNDOS)
                        return
                    except Exception:
                        return

                if not chat:
                    return

                is_grupo_ou_canal = bool(
                    getattr(chat, "megagroup", False)
                    or getattr(chat, "broadcast", False)
                    or getattr(chat, "participants_count", None) is not None
                    or event.is_group
                    or event.is_channel
                )
                if not is_grupo_ou_canal:
                    return

                nome_grupo = (
                    getattr(chat, "title", None)
                    or getattr(chat, "first_name", None)
                    or f"chat_{event.chat_id}"
                )
                if getattr(chat, "id", None) is not None:
                    cache_chats[int(chat.id)] = nome_grupo

            remetente = event.sender
            if remetente is None and event.sender_id is not None:
                try:
                    remetente = await chamar_com_retry_sqlite(event.get_sender)
                except Exception:
                    remetente = None

            nome_remetente = obter_nome_remetente(remetente, nome_grupo, event.sender_id)
            texto = event.raw_text or "[Sem texto / Media]"
            agora = datetime.now()
            timestamp = agora.strftime("%Y-%m-%d %H:%M:%S")
            linha_arquivo = f"[{timestamp}] [{nome_grupo}] {nome_remetente}: {texto}\n"
            ficheiro_txt = OUTPUT_DIR / f"{sanitizar_nome_ficheiro(nome_grupo)}.txt"

            async with file_lock:
                with ficheiro_txt.open("a", encoding="utf-8") as f:
                    f.write(linha_arquivo)

                contadores.setdefault(nome_grupo, 0)
                contadores[nome_grupo] += 1
                estado["ultimo_grupo"] = nome_grupo
                estado["ultima_hora"] = agora.strftime("%H:%M:%S")

            async with render_lock:
                if not estado.get("pausado", False):
                    renderizar_painel_limpo(contadores, estado, passo=0)

        estado["pausado"] = False
        async with render_lock:
            renderizar_painel_limpo(contadores, estado, passo=0)

        painel_task = asyncio.create_task(
            atualizar_painel_periodico(contadores, estado, render_lock)
        )

        await client.run_until_disconnected()
    finally:
        estado["pausado"] = True
        if painel_task and not painel_task.done():
            painel_task.cancel()
            try:
                await painel_task
            except asyncio.CancelledError:
                pass
        limpar_linha_atual()
        imprimir_resumo_grupos(contadores)
        if client.is_connected():
            await client.disconnect()


def aguardar_pausa(segundos: int) -> None:
    restante = max(1, int(segundos))
    while restante > 0:
        sys.stdout.write(f"\x1b[2K\r{YELLOW}⟳ Aguarda {restante}s antes de retomar...{RESET}")
        sys.stdout.flush()
        time.sleep(1)
        restante -= 1
    limpar_linha_atual()
    print()


def main() -> None:
    habilitar_ansi_windows()
    falhas_consecutivas = 0

    while True:
        try:
            api_id, api_hash = carregar_ou_pedir_api()
            asyncio.run(executar_sessao(api_id, api_hash))
            falhas_consecutivas = 0
            print(f"{YELLOW}⟳ Sessao encerrada.{RESET}")
            aguardar_pausa(REINICIO_BASE_SEGUNDOS)
        except KeyboardInterrupt:
            falhas_consecutivas = 0
            print(f"\n{PINK}⚡ Interrompido pelo utilizador.{RESET}")
            aguardar_pausa(REINICIO_BASE_SEGUNDOS)
        except FloodWaitError as fw:
            falhas_consecutivas += 1
            espera = fw.seconds + MARGEM_FLOOD_SEGUNDOS
            print(f"\n{RED}✖ FloodWait: Telegram pediu {fw.seconds}s.{RESET}")
            aguardar_pausa(espera)
        except Exception as erro:
            msg = str(erro)
            if "api_id/api_hash combination is invalid" in msg and CONFIG_FILE.exists():
                CONFIG_FILE.unlink(missing_ok=True)
                falhas_consecutivas = 0
                print(f"\n{RED}✖ API invalida: config_telegram.json apagado.{RESET}")
                aguardar_pausa(5)
            else:
                falhas_consecutivas += 1
                espera = min(
                    REINICIO_MAX_SEGUNDOS,
                    REINICIO_BASE_SEGUNDOS * (2 ** min(falhas_consecutivas - 1, 3)),
                )
                print(f"\n{RED}✖ Erro ({erro}).{RESET}")
                aguardar_pausa(espera)


if __name__ == "__main__":
    main()
