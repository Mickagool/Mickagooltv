"""Reordena a TV aberta das listas locais sem abrir nenhum endereço de mídia."""
from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FONTES = (
    'Canais.m3u8', 'CanaisBR01.m3u8', 'CanaisBR02.m3u8', 'CanaisBR03.m3u8',
    'CanaisBR04.m3u8', 'Só-Canais.m3u8', 'Só-Canais (2).m3u8',
    'Filmes-Series.m3u8', 'Filmes-Series-2.m3u8',
)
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


# Classificação etária, sozinha, não define pornografia. A regra só atua
# nos metadados da playlist e nunca tenta abrir o sinal.
ABA_EXPLICITA = re.compile(
    r'\b(?:xxx|porno|porn|pornografia|pornograficos?|pornograficas?|onlyfans|hentai)\b'
)
ABA_CANAIS_ADULTOS = re.compile(
    r'(?:(?:canais?|canal|tv|live|br) )?adultos?(?: 18)?(?: hetero| lgbt)?'
)
GENEROS = re.compile(r'\b(?:terror|horror|suspense|thriller|medo|adult swim)\b')
MARCA_EXPLICITA = re.compile(
    r'^(?:(?:br|bra|brasil|canal|tv|18|24h) )*'
    r'(?:my ?cam ?tv|sexy ?hot|sextreme|sex ?prive|playboy tv|brazzers|pornhub|'
    r'redlight hd|hot dorcel|dorcel tv|private tv|hustler tv|xvideos|onlyfans|'
    r'porno(?:grafia)?|xxx 18|xxx adulto|adulto [0-9]+)\b'
)
MARCA_TV = re.compile(
    r'(?:playboy|venus|sex zone|sex hot|brasileirinhas)(?: (?:tv|sd|hd|fhd|4k|h ?265|[0-9]+))*'
)
NOME_TVG = re.compile(rb'\btvg-name\s*=\s*"([^"]*)"',re.I)
EXTGRP = re.compile(rb'^#EXTGRP:\s*([^\r\n]*)',re.I|re.M)


@lru_cache(maxsize=4096)
def nome_grupo(valor):
    return normalizar(valor.decode('utf-8','replace'))


def grupo_bloco(bloco):
    g = GRUPO.search(bloco.partition(b'\n')[0])
    if not g or not g[1].strip():
        g = EXTGRP.search(bloco)
    return nome_grupo(g[1]) if g else ''


def pornografia(bloco,grupo,tv):
    if ABA_EXPLICITA.search(grupo) and not re.search(r'\b(?:colecao|franquia|trilogia) xxx\b',grupo):
        return True
    aba = bool(ABA_CANAIS_ADULTOS.fullmatch(grupo))
    if not (tv or aba or not grupo or grupo in ('outros','variedades','geral','sem categoria','diversos')):
        return False
    titulo = normalizar(campos(bloco)[1])
    tvg = NOME_TVG.search(bloco.partition(b'\n')[0])
    nomes = [titulo]
    if tvg:
        nomes.append(normalizar(tvg[1].decode('utf-8','replace')))
    if any(MARCA_EXPLICITA.match(n) or MARCA_TV.fullmatch(n) for n in nomes):
        return True
    if GENEROS.search(grupo) or any(GENEROS.search(n) for n in nomes):
        return False
    return aba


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
        depois = Counter()
        for b in blocos:
            grupo = grupo_bloco(b)
            if pornografia(b,grupo,TV.match(grupo)):
                raise ValueError('Canal explícito ainda presente na saída')
            depois[conteudo(b)] += 1
    if antes != depois:
        raise ValueError(f'{path.name} não preservou todas as entradas autorizadas')
    return depois.total()


def gerar(root, destino):
    """Reúne as nove fontes. Nenhum identificador ou endereço é deduplicado."""
    destino = Path(destino)
    if destino.resolve() in [(root/nome).resolve() for nome in FONTES]:
        raise ValueError('A saída deve ser separada das origens.')
    antes = Counter()
    retiradas = Counter()
    revisar = Counter()
    preservados = 0
    verificar_nomes = Counter()
    recebidas = 0
    abertos = []
    with tempfile.TemporaryDirectory(dir=destino.parent) as pasta, \
            tempfile.TemporaryFile() as outros, tempfile.TemporaryFile() as restante:
        for nome in FONTES:
            total = 0
            with (root/nome).open('rb') as entrada:
                blocos = ler(entrada)
                next(blocos)  # Um único cabeçalho para a lista final.
                for b in blocos:
                    total += 1
                    grupo = grupo_bloco(b)
                    tv = nome.startswith('Só-Canais') or (GRUPO.search(b.partition(b'\n')[0]) and TV.match(grupo))
                    if pornografia(b,grupo,tv):
                        retiradas[grupo or 'sem grupo'] += 1
                        continue
                    if GENEROS.search(grupo):
                        preservados += 1
                    if re.search(r'\b(?:adultos?|adults?|xxx|sex|eroticos?|eroticas?|privacy|18)\b',grupo):
                        revisar[grupo] += 1
                    antes[conteudo(b)] += 1
                    if tv:
                        titulo = campos(b)[1]
                        if re.search(r'\b(?:xxx|porn\w*|adultos?|sexy|hentai|onlyfans|mycamtv)\b',normalizar(titulo)):
                            verificar_nomes[grupo] += 1
                        canal = classificar(b,nome,*campos(b))
                        if canal:
                            abertos.append(canal)
                            continue
                    arquivo = outros if tv else restante
                    arquivo.write(b if b.endswith(b'\n') else b+b'\n')
                if not total:
                    raise ValueError(f'{nome} sem entradas. A publicação anterior permanece disponível.')
                recebidas += total
                print(f'{nome} | {total} entradas',flush=True)
        if not abertos:
            raise ValueError('Grade aberta não reconhecida. A publicação anterior permanece disponível.')
        novo = Path(pasta)/'MickagoolTV.m3u'
        with novo.open('wb') as saida:
            saida.write(b'#EXTM3U\n')
            organizar(abertos,saida)
            for origem in outros,restante:
                origem.seek(0)
                shutil.copyfileobj(origem,saida)
        quantidade = conferir(novo,antes)
        if quantidade + retiradas.total() != recebidas:
            raise ValueError('Contagem das nove fontes divergente')
        print(f'Retiradas por grupo | {dict(retiradas)}')
        print(f'Outros grupos de canais a conferir | {dict(verificar_nomes)}')
        print(f'Outras classificações mantidas | {dict(revisar)}')
        print(f'{recebidas} lidas | {retiradas.total()} retiradas | {preservados} nas categorias de terror e suspense')
        novo.replace(destino)
        print(f'{len(FONTES)} playlists | {len(abertos)} abertas | {quantidade} entradas conferidas')
        return quantidade


if __name__=='__main__':
    import sys
    gerar(ROOT,Path(sys.argv[1]))
