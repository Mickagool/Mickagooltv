"""Reordena a TV aberta das listas locais sem abrir nenhum endereço de mídia."""
from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = 'https://raw.githubusercontent.com/Mickagool/Mickagooltv/master/catalogo/'
FONTES = {
    'Canais.m3u8': '01-canais.m3u',
    'CanaisBR01.m3u8': '02-canais-br01.m3u',
    'CanaisBR02.m3u8': '03-canais-br02.m3u',
    'CanaisBR03.m3u8': '04-canais-br03.m3u',
    'CanaisBR04.m3u8': '05-canais-br04.m3u',
    'Só-Canais.m3u8': '06-so-canais.m3u',
    'Só-Canais (2).m3u8': '07-so-canais-2.m3u',
    'Filmes-Series.m3u8': '08-filmes-series.m3u',
    'Filmes-Series-2.m3u8': '09-filmes-series-2.m3u',
}
# Desempate entre anúncios equivalentes. Todas as versões ficam na grade.
ORDEM_FONTE = ('Só-Canais.m3u8', 'CanaisBR03.m3u8', 'Canais.m3u8',
               'CanaisBR02.m3u8', 'Só-Canais (2).m3u8', 'CanaisBR04.m3u8',
               'CanaisBR01.m3u8', 'Filmes-Series.m3u8', 'Filmes-Series-2.m3u8')
GRUPO = re.compile(rb'\bgroup-title\s*=\s*"([^"]*)"', re.I)
NUMERO = re.compile(rb'\btvg-chno\s*=\s*(?:"[^"]*"|[^\s,]+)', re.I)
COMMA = re.compile(rb'^(?:[^",]|"[^"]*")*,')
QUAL = re.compile(r'\b(?:sd|hd|fhd|full hd|uhd|[48]k|h ?26[45]|hevc|1080p?|720p?|p)\b')
TV = re.compile(r'^(?:canais?\b|tv aberta\b|abertos\b|especial 24h\b|a fazenda\b|jogos de hoje\b|guia de jogos\b)')
REDE = re.compile(r'^(?:rede )?(globo|sbt|record|band|rede ?tv)\b')
FORA_DA_ABERTA = re.compile(r'\b(?:news|noticias|sports?|esportes|24h|ppv|globoplay|novelas|plus|recordplus|radio|radios|adultos)\b')
REGIAO = re.compile(r'\b(?:pernambuco|pe|recife|asa branca|caruaru|petrolina|guararapes|tv jornal|tv tribuna pe)\b')
PRINCIPAIS = ('globo', 'sbt', 'record', 'band', 'redetv')
SECOES = {
    'globo': '04 • Globo e afiliadas',
    'sbt': '05 • SBT e afiliadas',
    'record': '06 • Record e afiliadas',
    'band': '07 • Band e afiliadas',
    'redetv': '08 • RedeTV! e afiliadas',
}
OUTRAS = {
    'cultura': '09 • Cultura e educação', 'brasil': '09 • Cultura e educação',
    'futura': '09 • Cultura e educação', 'gazeta': '10 • Outras emissoras abertas',
    'rede brasil': '10 • Outras emissoras abertas', 'cnt': '10 • Outras emissoras abertas',
    'senado': '11 • Canais públicos', 'camara': '11 • Canais públicos',
    'justica': '11 • Canais públicos', 'gov': '11 • Canais públicos',
}


def normalizar(texto):
    texto = unicodedata.normalize('NFKD', texto.casefold())
    return re.sub('[^a-z0-9]+', ' ', ''.join(c for c in texto if not unicodedata.combining(c))).strip()


def ler(arquivo):
    """Entrega o cabeçalho e depois cada bloco, com opções, endereços e finais de linha originais."""
    bloco = bytearray()
    for linha in arquivo:
        if linha.lstrip()[:8].upper() == b'#EXTINF:':
            yield bytes(bloco)
            bloco.clear()
        bloco.extend(linha)
    yield bytes(bloco)


def conteudo(bloco):
    # A comparação inclui a URL, todos os parâmetros e as diretivas do player.
    return hashlib.sha256(bloco.partition(b'\n')[2].removesuffix(b'\n')).digest()


def campos(bloco):
    linha = bloco.partition(b'\n')[0]
    grupo = GRUPO.search(linha)
    virgula = COMMA.match(linha)
    titulo = linha[virgula.end():] if virgula else b''
    return (normalizar(grupo[1].decode('utf-8', 'replace')) if grupo else '',
            titulo.decode('utf-8', 'replace').strip())


def rede(grupo, nome):
    """Classifica apenas a grade aberta. O restante fica na lista completa de origem."""
    if FORA_DA_ABERTA.search(grupo+' '+nome) or (grupo.endswith(' sbt') and 'silvio santos' in nome):
        return ''
    if nome.startswith(('canal brasil','globonews', 'bandnews', 'bandsports', 'recordnews', 'sbt news', 'sbt tvzyn')):
        return ''
    candidato = REDE.match(nome)
    if candidato:
        return candidato[1].replace(' ', '')
    emissora = re.sub(r'^(?:canal|tv) ', '', nome)
    if emissora in OUTRAS:
        return emissora
    if emissora.startswith('gazeta '):
        return 'gazeta'
    if emissora == 'rede cnt':
        return 'cnt'
    if 'abertos' in grupo or 'tv aberta' in grupo:
        return 'outras'
    for n in PRINCIPAIS:
        if re.search(r'\b'+n+r'\b',grupo):
            return n
    return ''


@dataclass(frozen=True)
class Canal:
    bloco: bytes
    fonte: str
    nome: str
    emissora: str
    qualidade: tuple
    local: bool
    nacional: bool

    @property
    def secao(self):
        if self.local:
            return '02 • Pernambuco'
        if 'nordeste' in self.nome:
            return '03 • Nordeste'
        if self.emissora in SECOES:
            return SECOES[self.emissora]
        return OUTRAS.get(self.emissora,'10 • Outras emissoras abertas')

    @property
    def ordem(self):
        return self.qualidade, ORDEM_FONTE.index(self.fonte), self.nome


def classificar(bloco, fonte, grupo, titulo):
    nome = normalizar(titulo)
    base = re.sub(r'\s+', ' ', QUAL.sub(' ', nome)).strip()
    base = re.sub(r' [123]$', '', base)
    n = rede(grupo, base)
    if not n:
        return None
    # A resolução é a anunciada pelo catálogo. Não há teste de sinal nem filtro de codec.
    resolucao = next((i for i,p in enumerate((r'\b(fhd|full hd|1080p?)\b',r'\b(hd|720p?)\b',
                        r'\b(4k|8k|uhd)\b',r'\bsd\b')) if re.search(p,nome)),4)
    qualidade = (bool(re.search(r'\b(?:h ?265|hevc)\b', nome)), resolucao)
    chave = re.sub(r'\btv\b', ' ',base)
    chave = ' '.join(chave.split())
    nacional = chave in (n, n+' nacional', 'rede '+n) or base in ('redetv','rede tv')
    return Canal(bloco,fonte,base,n,qualidade,bool(REGIAO.search(base)),nacional)


def grade(canais):
    """Uma opção por rede na abertura, depois região, afiliadas e todas as alternativas."""
    escolhidos = set()
    frente = []
    def incluir(indices, criterio):
        opcoes = [i for i in indices if i not in escolhidos]
        if opcoes:
            i = min(opcoes, key=lambda i:criterio(canais[i]))
            escolhidos.add(i)
            frente.append(i)

    def prioridade(c):
        if c.local:
            localidade = 1 if 'asa branca' in c.nome else 0
        elif c.nacional:
            localidade = 2
        elif 'nordeste' in c.nome:
            localidade = 3
        elif re.search(r'\b(?:sp|sao paulo)\b', c.nome):
            localidade = 4
        else:
            localidade = 5
        return localidade, c.ordem

    for n in PRINCIPAIS:
        incluir((i for i,c in enumerate(canais) if c.emissora==n),prioridade)
    if not any('asa branca' in canais[i].nome for i in frente):
        incluir((i for i,c in enumerate(canais) if 'asa branca' in c.nome),lambda c:c.ordem)
    for n in ('globo','sbt'):
        if not any(canais[i].emissora==n and canais[i].nacional for i in frente):
            incluir((i for i,c in enumerate(canais) if c.emissora==n and c.nacional),
                    lambda c:(not (n=='sbt' and campos(c.bloco)[1].upper()=='SBT'), c.ordem))
    for n in OUTRAS:
        incluir((i for i,c in enumerate(canais) if c.emissora==n),lambda c:c.ordem)
    for i in frente:
        yield '01 • TV aberta', canais[i]
    resto = (c for i,c in enumerate(canais) if i not in escolhidos)
    for c in sorted(resto, key=lambda c:(c.secao, SECOES.get(c.emissora,''), c.nome, c.ordem)):
        yield c.secao,c


def organizar(canais, destino):
    for numero,(grupo,canal) in enumerate(grade(canais),1):
        linha,sep,corpo = canal.bloco.partition(b'\n')
        if not sep or not COMMA.match(linha):
            destino.write(canal.bloco if canal.bloco.endswith(b'\n') else canal.bloco+b'\n')
            continue
        attrs = f'group-title="{grupo}" tvg-chno="{numero}"'.encode()
        linha = NUMERO.sub(b'',linha)
        if GRUPO.search(linha):
            linha = GRUPO.sub(attrs,linha,count=1)
        else:
            pos = COMMA.match(linha).end()-1
            linha = linha[:pos]+b' '+attrs+linha[pos:]
        destino.write(linha+sep+corpo)
        if not corpo.endswith(b'\n'):
            destino.write(b'\n')


def conferir(path, antes):
    with path.open('rb') as f:
        blocos = ler(f)
        next(blocos)
        depois = Counter(conteudo(b) for b in blocos)
    if antes != depois:
        raise ValueError(f'{path.name} não preservou todas as entradas da origem')
    return depois.total()


def processar(path, copia, todos, restantes, inventario):
    abertos = []
    antes = Counter()
    ao_vivo = 0
    with path.open('rb') as original, tempfile.TemporaryFile() as outros:
        blocos = ler(original)
        cabecalho = next(blocos)
        for b in blocos:
            chave = conteudo(b)
            antes[chave] += 1
            linha = b.partition(b'\n')[0]
            g = GRUPO.search(linha)
            # Não interpreta títulos de filmes ou episódios como nomes de emissoras.
            tv = path.name.startswith('Só-Canais') or (g and TV.match(normalizar(g[1].decode('utf-8','replace'))))
            if tv:
                ao_vivo += 1
                inventario[chave] += 1
                canal = classificar(b,path.name,*campos(b))
                if canal:
                    abertos.append(canal)
                    continue
                restantes.write(b if b.endswith(b'\n') else b+b'\n')
            outros.write(b)
        if not antes:
            raise ValueError(f'{path.name} sem entradas. Mantida a publicação anterior.')
        with copia.open('wb') as f:
            f.write(cabecalho)
            organizar(abertos,f)
            outros.seek(0)
            shutil.copyfileobj(outros,f)
    total = conferir(copia,antes)
    todos.extend(abertos)
    print(f'{path.name} | {total} entradas | {len(abertos)} abertas | endereços conferidos',flush=True)
    return total,ao_vivo,len(abertos)


def indice(linhas,abertos,ao_vivo):
    def numero(n):
        return f'{n:,}'.replace(',','.')
    out = [
        '# Mickagool TV', '',
        'No aplicativo de IPTV, escolha **Adicionar lista por URL** e cole o link da lista desejada.', '',
        f'**[TV aberta]({RAW}tv-aberta.m3u)** · {numero(abertos)} opções, incluindo as reservas. '
        'Globo, SBT, Record e Band ficam juntas no início. As alternativas de Pernambuco vêm na seção seguinte.', '',
        f'**[Canais reunidos]({RAW}canais.m3u)** · {numero(ao_vivo)} entradas de TV. '
        'Começa com a mesma grade e continua com os demais grupos de canais.', '',
        '## Nove listas completas', '',
        'Cada link abre uma playlist direta. As versões com TV aberta recebem a grade no começo. '
        'Os demais itens seguem na ordem original.', '',
        '| Playlist | Entradas | TV aberta |',
        '| --- | ---: | ---: |',
    ]
    for nome,(total,_,quantidade) in linhas.items():
        out.append(f'| [{nome}]({RAW}listas/{FONTES[nome]}) | {numero(total)} | {numero(quantidade)} |')
    out.extend(['', 'Os números contam entradas, incluindo sinais repetidos e qualidades alternativas. '
                'Canais e CanaisBR01 permanecem independentes mesmo quando o conteúdo coincide.', '',
                'A [atualização](https://github.com/Mickagool/Mickagooltv/actions/workflows/catalogo.yml) '
                'lê as nove fontes da raiz após alterações, a cada seis horas ou por acionamento manual. '
                'Ela confere endereços e opções de reprodução sem acessar os servidores. '
                'Um endereço novo entra quando a lista de origem é atualizada.', ''])
    return '\n'.join(out)


def gerar(root=ROOT):
    destino = root/'catalogo'
    destino.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryFile() as restantes:
        tmp = Path(d)
        (tmp/'listas').mkdir()
        todos,linhas,inventario = [],{},Counter()
        for entrada,saida in FONTES.items():
            linhas[entrada] = processar(root/entrada,tmp/'listas'/saida,todos,restantes,inventario)
        if not todos:
            raise ValueError('Nenhum canal aberto reconhecido. Mantida a grade anterior.')
        aberta = tmp/'tv-aberta.m3u'
        tv = tmp/'canais.m3u'
        with aberta.open('wb') as f:
            f.write(b'#EXTM3U\n')
            organizar(todos,f)
        conferir(aberta,Counter(conteudo(c.bloco) for c in todos))
        with tv.open('wb') as f, aberta.open('rb') as inicio:
            shutil.copyfileobj(inicio,f)
            restantes.seek(0)
            shutil.copyfileobj(restantes,f)
        qtd = conferir(tv,inventario)
        (tmp/'README.md').write_text(indice(linhas,len(todos),qtd),encoding='utf-8')
        # Só o catálogo gerado recebe arquivos após a conferência das nove fontes.
        (destino/'listas').mkdir(exist_ok=True)
        for arquivo in tmp.rglob('*'):
            if arquivo.is_file():
                shutil.copyfile(arquivo,destino/arquivo.relative_to(tmp))
        print(f'{len(linhas)} playlists | {len(todos)} abertas | {qtd} canais com alternativas')


if __name__=='__main__':
    gerar()
