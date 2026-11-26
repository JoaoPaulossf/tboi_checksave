import requests
from bs4 import BeautifulSoup
from database.conexao import conectar
import sqlite3
import json
import re

URL_API = "https://bindingofisaacrebirth.wiki.gg/api.php"
headers = {
    "User-Agent": "IsaacDBBuilder/1.0 (linkmagnofxd@gmail.com)"
}

def limparTexto(texto):
    # Remove sujeiras de formatação HTML
    texto = texto.replace("\u200d", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", texto).strip()

def buscarQualidadesItem():
    params = {
        "action": "parse",
        "page": "Items",
        "format": "json",
        "prop": "text"
    }

    response = requests.get(URL_API, params=params, headers=headers).json()
    html_limpo = response["parse"]["text"]["*"]
    soup = BeautifulSoup(html_limpo, "html.parser")

    qualidades = {}

    for tabela in soup.find_all("table", class_="wikitable"):
        linhas = tabela.find_all("tr")
        for linha in linhas[1:]:  # Ignora o cabeçalho
            colunas = linha.find_all(["td", "th"])
            if len(colunas) >= 5:
                nome = limparTexto(colunas[0].get_text()).lower()
                qual_texto = limparTexto(colunas[-1].get_text())[0]
                if qual_texto.isdigit():
                    qualidades[nome] = int(qual_texto)
    return qualidades

def expandirTabela(tabela):
    """Resolve células mescladas (rowspan/colspan) para manter as colunas alinhadas."""
    linhas = tabela.find_all("tr")
    matriz = []
    spans = {}
    for r, tr in enumerate(linhas):
        linha_atual = []
        celulas = tr.find_all(["th", "td"])
        c, ptr = 0, 0
        while ptr < len(celulas) or (r, c) in spans:
            if (r, c) in spans:
                celula, rest = spans.pop((r, c))
                linha_atual.append(celula)
                if rest > 1:
                    spans[(r + 1, c)] = (celula, rest - 1)
                c += 1
            else:
                celula = celulas[ptr]
                ptr += 1
                rs = int(celula.get("rowspan", 1))
                cs = int(celula.get("colspan", 1))
                for _ in range(cs):
                    linha_atual.append(celula)
                    if rs > 1:
                        spans[(r + 1, c)] = (celula, rs - 1)
                    c += 1
        matriz.append(linha_atual)
    return matriz

def extrairCompletionMarks():
    params = {"action": "parse", "page": "Completion_Marks", "format": "json", "prop": "text"}
    resp = requests.get(URL_API, params=params, headers=headers).json()
    soup = BeautifulSoup(resp["parse"]["text"]["*"], "html.parser")
    tabelas = soup.find_all("table", class_="wikitable")

    registros = []
    # tabelas[0] = Personagens Normais | tabelas[1] = Personagens Tainted
    for tabela in tabelas[:2]:
        matriz = expandirTabela(tabela)
        cabecalhos = [limparTexto(th.get_text()) for th in matriz[0]]
        idx_boss = cabecalhos.index("Associated Boss")

        # Mapeia índice da coluna -> Nome do Personagem
        col_personagens = {}
        for idx, col in enumerate(cabecalhos):
            if col.endswith("Unlock") and "All " not in col:
                nome_pers = limparTexto(col.replace("Unlock", ""))
                col_personagens[idx] = nome_pers

        for linha in matriz[1:]:
            if len(linha) <= idx_boss:
                continue
            nome_boss = limparTexto(linha[idx_boss].get_text(" ", strip=True))
            # Padroniza "Mom's Heart or It Lives!" para "Mom's Heart"
            if "Mom's Heart" in nome_boss:
                nome_boss = "Mom's Heart"

            for idx_col, nome_pers in col_personagens.items():
                if idx_col >= len(linha):
                    continue
                celula = linha[idx_col]
                
                # Pega os nomes dos itens nos atributos 'title' dos links <a>
                itens = []
                for a in celula.find_all("a", title=True):
                    titulo = limparTexto(a["title"])
                    if titulo and not titulo.startswith("File:") and titulo not in itens:
                        itens.append(titulo)
                
                if itens:
                    registros.append({
                        "personagem": nome_pers,
                        "boss": nome_boss,
                        "itens": itens
                    })
    return registros

def popularBanco(registros, qualidades):
    conn = conectar()
    cursor = conn.cursor()

    for reg in registros:
        pers = reg["personagem"]
        boss = reg["boss"]

        # 1. Garante o Personagem e pega o ID real no banco
        cursor.execute(
            "INSERT OR IGNORE INTO personagem (nome, desbloqueado) VALUES (?, ?)",
            (pers, 0)
        )
        cursor.execute("SELECT id_personagem FROM personagem WHERE nome = ?", (pers,))
        id_pers = cursor.fetchone()[0]

        # 2. Garante o Boss e pega o ID real no banco
        cursor.execute("INSERT OR IGNORE INTO boss (nome) VALUES (?)", (boss,))
        cursor.execute("SELECT id_boss FROM boss WHERE nome = ?", (boss,))
        id_boss = cursor.fetchone()[0]

        # 3. Garante a relação na tabela 'progresso' e pega o ID real
        cursor.execute(
            "INSERT OR IGNORE INTO progresso (id_personagem, id_boss, concluido) VALUES (?, ?, ?)",
            (id_pers, id_boss, 0)
        )
        cursor.execute(
            "SELECT id_progresso FROM progresso WHERE id_personagem = ? AND id_boss = ?",
            (id_pers, id_boss)
        )
        id_prog = cursor.fetchone()[0]

        # 4. Insere o Item ignorando se já existir para aquele progresso
        for nome_item in reg["itens"]:
            qual = qualidades.get(nome_item.lower(), None)
            cursor.execute(
                "INSERT OR IGNORE INTO item (id_progresso, nome, qualidade) VALUES (?, ?, ?)",
                (id_prog, nome_item, qual)
            )

    conn.commit()
    conn.close()
    print("Banco 'isaac.db' populado com sucesso!")

if __name__ == "__main__":
    print("1/3 - Buscando qualidades dos itens...")
    qualidades = buscarQualidadesItem()
    
    print("2/3 - Extraindo marcas de conclusão e unlocks...")
    registros = extrairCompletionMarks()
    
    # Salva um backup legível do que foi extraído antes de jogar no banco
    with open("wiki_extraida.json", "w", encoding="utf-8") as f:
        json.dump(registros, f, indent=4, ensure_ascii=False)
        
    print("3/3 - Inserindo no SQLite...")
    popularBanco(registros, qualidades)
