"""Gera a grade brasileira por metadados, sem consultar os servidores de mídia."""
from __future__ import annotations

import re
import shutil
import tempfile
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FONTES = (
    'Canais.m3u8', 'CanaisBR01.m3u8', 'CanaisBR02.m3u8', 'CanaisBR03.m3u8',
    'CanaisBR04.m3u8', 'Só-Canais.m3u8', 'Só-Canais (2).m3u8',
    'Filmes-Series.m3u8', 'Filmes-Series-2.m3u8',
)
ORDEM_FONTE = ('Só-Canais.m3u8', 'CanaisBR03.m3u8', 'Canais.m3u8',
               'CanaisBR02.m3u8', 'Só-Canais (2).m3u8', 'CanaisBR04.m3u8',
               'CanaisBR01.m3u8', 'Filmes-Series.m3u8', 'Filmes-Series-2.m3u8')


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


# Leia os metadados antes da primeira vírgula fora de aspas.
COMMA = re.compile(rb'^(?:[^",]|"[^"]*")*,')
GRUPO = re.compile(rb'\bgroup-title\s*=\s*"([^"]*)"', re.I)
NOME_TVG = re.compile(rb'\btvg-name\s*=\s*"([^"]*)"', re.I)
EXTGRP = re.compile(rb'^(#EXTGRP:[ \t]*)([^\r\n]*)', re.I | re.M)
EDITORIAL = re.compile(rb'\s+(?:group-title|tvg-chno|tvg-name)\s*=\s*(?:"[^"]*"|[^\s,]+)', re.I)
IDENTIFICACAO = re.compile(rb'\s+(?:tvg-id|tvg-logo|tvg-shift)\s*=\s*(?:"[^"]*"|[^\s,]+)', re.I)
TV = re.compile(r'^(?:(?:z|br|[0-9]+) )*(?:canais?|tv aberta|abertos?|ao vivo|live|'
                r'especial 24h|a fazenda|jogos de hoje|guia de jogos|radios?|area do cliente)\b')
VOD = re.compile(rb'/(?:movie|series|vod)/|\.(?:mp4|mkv|avi|mov|webm|m4v|wmv|mpg|mpeg)$', re.I)
VOD_GRUPO = re.compile(r'^(?:filmes?|series?|vod|novelas?|colecoes|temporadas?)\b')
EXPLICITO = re.compile(r'\b(?:xxx|porno|porn|pornografia|pornografic[oa]s?|onlyfans|hentai|sex explicit[oa])\b')
ABA_ADULTA = re.compile(
    r'(?:(?:z|xx|br|tv|live|canais?|canal|\d+) )*(?:adult[oa]?s?|adult channel|sex shop)'
    r'(?: (?:18|hetero|lgbt|gay|trans|vip|hd|fhd|br|brasil|privado|privacy|hot|sex|erotic[oa]s?))*'
)
PROTEGIDOS = re.compile(r'\b(?:terror|horror|suspense|thriller|medo|adult swim)\b')
MARCA = re.compile(
    r'^(?:(?:br|bra|brasil|canal|tv|18|24h|adultos?|[0-9]+) )*'
    r'(?:my ?cam ?tv|sexy ?hot|sextreme|sex ?prive|playboy tv|brazzers|pornhub|redlight hd|'
    r'(?:hot )?dorcel(?: tv)?|private tv|hustler(?: tv)?|xvideos|onlyfans|hot ?go|'
    r'porno(?:grafia)?|xxx (?:18|adulto|24h)|adulto [0-9]+|sex ?zone|sex ?hot|brasileirinhas)\b'
)
MARCA_TV = re.compile(r'(?:playboy|venus|sexy)(?: (?:tv|sd|hd|fhd|4k|h ?265|[0-9]+))*')
PAISES = re.compile(
    r'\b(?:usa|eua|estados unidos|latinos?|latam|latinoamerica|mexico|argentina|colombia|'
    r'equador|ecuador|paragua[yi]|urugua[yi]|peru|chile|venezuela|bolivia|costa rica|honduras|'
    r'guatemala|cuba|dominicana|puerto rico|panama|el salvador|nicaragua|canada|portugal|'
    r'espanha|espana|italia|alemanha|franca|inglaterra|reino unido|uk|japao|china|arabes|'
    r'internacionais|estrangeiros|hispanos)\b'
)
SIGLA_PAIS = re.compile(
    r'^\s*(?:MX|MEX|USA?|EUA|AR|ARG|CO|COL|EC|PY|UY|CL|VE|BO|ES|PT|UK|FR|DE|IT|LAT)'
    r'\s*[:|»⫸-]\s*', re.I
)
EXTERIOR = re.compile(r'^(?:cnn (?:international|internacional|pt)|bbc news|sky news|fox news|'
                       r'tv5 ?monde|nhk world|rai(?: italia| international)?|rtp internacional)\b')
SERVICO = re.compile(r'\b(?:area (?:do )?cliente|central do assinante|avisos do servidor|radios?(?: fm)?)\b')


@lru_cache(maxsize=8192)
def nome_grupo(valor):
    return normalizar(valor.decode('utf-8', 'replace'))


def grupo_bloco(bloco):
    g = GRUPO.search(bloco.partition(b'\n')[0])
    if g and g[1].strip():
        return nome_grupo(g[1])
    outro = EXTGRP.search(bloco)
    return nome_grupo(outro[2]) if outro else ''


def campos(bloco):
    linha = bloco.partition(b'\n')[0]
    virgula = COMMA.match(linha)
    titulo = linha[virgula.end():].strip() if virgula else b''
    if not titulo:
        tvg = NOME_TVG.search(linha)
        titulo = tvg[1].strip() if tvg else b''
    return grupo_bloco(bloco), titulo.decode('utf-8', 'replace')


def midia(bloco):
    corpo = bloco.partition(b'\n')[2]
    if not corpo.startswith(b'#'):
        return corpo.partition(b'\n')[0].strip()
    return next((l.strip() for l in corpo.splitlines() if l.strip() and not l.lstrip().startswith(b'#')), b'')


def ao_vivo(fonte, grupo, bloco):
    """Em fontes mistas o caminho da mídia ajuda a proteger o VOD, inclusive eventos gravados."""
    url = midia(bloco).partition(b'?')[0].partition(b'|')[0].partition(b'#')[0]
    if 'canais' in grupo and ABA_ADULTA.fullmatch(grupo):
        return True
    if VOD.search(url):
        return False
    if TV.match(grupo) or ABA_ADULTA.fullmatch(grupo):
        return True
    if ('24' in grupo and re.search(r'\b24 ?h(?:oras)?\b', grupo)) or b'/live/' in url.lower():
        return True
    if VOD_GRUPO.match(grupo) or fonte.startswith('Filmes-Series'):
        return False
    return bool(fonte.startswith('Só-Canais') or url.lower().endswith((b'.ts', b'.m3u8', b'.mpd')) or
                PAISES.fullmatch(grupo) or EXPLICITO.search(grupo))


def pornografia(bloco, grupo, tv):
    if EXPLICITO.search(grupo) and not re.search(r'\b(?:colecao|franquia|trilogia) xxx\b', grupo):
        return True
    aba = bool(ABA_ADULTA.fullmatch(grupo))
    if not (tv or aba or grupo in ('', 'outros', 'variedades', 'geral', 'sem categoria', 'diversos')):
        return False
    nomes = [normalizar(campos(bloco)[1])]
    tvg = NOME_TVG.search(bloco.partition(b'\n')[0])
    if tvg:
        nomes.append(normalizar(tvg[1].decode('utf-8', 'replace')))
    if any(MARCA.match(n) or MARCA_TV.fullmatch(n) for n in nomes):
        return True
    # Adult Swim e terror +18 podem vir misturados com o grupo de adultos.
    return aba and not any(PROTEGIDOS.search(s) for s in [grupo, *nomes])


def exclusao(bloco, grupo, titulo):
    extra = EXTGRP.search(bloco)
    grupos = {grupo}
    if extra:
        grupos.add(nome_grupo(extra[2]))
    if any(pornografia(bloco, g, True) for g in grupos):
        return 'adultos'
    if any(SERVICO.search(g) for g in grupos) or normalizar(titulo) in (
            'area do cliente', 'guia de canais', 'atualizacao de conteudos'):
        return 'servico'
    if any(PAISES.search(g) for g in grupos) or SIGLA_PAIS.match(titulo) or EXTERIOR.match(normalizar(titulo)):
        return 'exterior'
    return ''


# Só a apresentação pode variar entre cópias do mesmo sinal. Parâmetros,
# cabeçalhos HTTP, opções do player e valores de consulta fazem parte da chave.
def sinal(bloco):
    linha, _, corpo = bloco.partition(b'\n')
    virgula = COMMA.match(linha)
    cab = linha[:virgula.end()-1] if virgula else linha
    opcoes = IDENTIFICACAO.sub(b'', EDITORIAL.sub(b'', cab)).strip()
    dados = (l for l in corpo.splitlines() if l.strip() and not EXTGRP.match(l))
    return opcoes, tuple(dados)


def apresentar(bloco, grupo, numero, nome):
    linha, _, corpo = bloco.partition(b'\n')
    virgula = COMMA.match(linha)
    if not virgula:
        raise ValueError('Cabeçalho ao vivo sem separador de título')
    cab = EDITORIAL.sub(b'', linha[:virgula.end()-1]).rstrip()
    fim = b'\r\n' if linha.endswith(b'\r') else b'\n'
    nome = nome.replace('"', '”')
    meta = f' tvg-name="{nome}" group-title="{grupo}" tvg-chno="{numero}",{nome}'.encode()
    corpo = EXTGRP.sub(lambda m: m[1] + grupo.encode(), corpo)
    return cab + meta + fim + corpo + (b'' if corpo.endswith(b'\n') else b'\n')


# Os números das categorias são só para ordenação, sem faixas de capacidade.
ABERTA = '01 • TV aberta'
ESPORTE = '02 • Esportes'
FUTEBOL = '03 • Futebol'
PREMIERE = '04 • Premiere'
UFC = '05 • UFC'
LUTAS = '06 • Lutas'
MOTOR = '07 • Fórmula 1 e motor'
BASQUETE = '08 • Basquete'
NOTICIAS = '09 • Notícias'
DOCS = '10 • Documentários'
CINEMA = '11 • Cinema e séries'
INFANTIL = '12 • Infantil'
VARIEDADES = '13 • Variedades'
MUSICA = '14 • Música'
FE = '15 • Religiosos'
REALITY = '16 • Reality shows'
FILMES24 = '17 • Filmes 24h'
SERIES24 = '18 • Séries 24h'
ANIMES24 = '19 • Animes 24h'
DESENHOS24 = '20 • Desenhos 24h'
NOVELAS24 = '21 • Novelas 24h'
SHOWS24 = '22 • Shows 24h'
MAIS24 = '23 • Variedades 24h'
PAUSA = '24 • Relaxar'
RESERVAS = '99 • Sinais alternativos'

REDE = re.compile(r'^(?:tv |rede )?(globo|sbt|record(?:tv)?|band|rede ?tv)\b')
FAMILIAS = ('globo', 'sbt', 'record', 'band', 'redetv')
REGIAO = re.compile(r'\b(?:pernambuco|pe|recife|asa branca|caruaru|petrolina|guararapes|'
                    r'paraiba|ceara|bahia|sergipe|alagoas|nordeste|piau[ií]|natal|fortaleza|'
                    r'joao pessoa|cabo branco|verdes mares|cabugi|teresina|sao luis|manaira)\b')
OUTRAS = {
    'cultura': 'TV Cultura', 'tv cultura': 'TV Cultura', 'tv brasil': 'TV Brasil',
    'tv gazeta': 'TV Gazeta', 'gazeta': 'TV Gazeta', 'tv gazeta sp': 'TV Gazeta',
    'rede brasil': 'Rede Brasil', 'rede cnt': 'Rede CNT', 'cnt': 'Rede CNT',
    'canal futura': 'Futura', 'futura': 'Futura', 'tv diario': 'TV Diário',
    'tv diario fortaleza': 'TV Diário', 'tv pampa': 'TV Pampa', 'tv pampa rs': 'TV Pampa',
    'tve': 'TVE', 'tv senado': 'TV Senado', 'tv camara': 'TV Câmara',
    'tv justica': 'TV Justiça', 'canal gov': 'Canal Gov', 'assembleia legislativa': 'Assembleia Legislativa',
    'canal rural': 'Canal Rural', 'canal do boi': 'Canal do Boi', 'agro mais': 'AgroMais',
    'agromais': 'AgroMais', 'terra viva': 'Terra Viva', 'agro canal': 'Agro Canal',
    'ideal tv': 'Ideal TV', 'rede 21': 'Rede 21', 'tv ws brasil': 'TV WS Brasil',
}
AFILIADAS = {
    'asa branca': 'Globo Asa Branca', 'tv asa branca': 'Globo Asa Branca',
    'tv jornal': 'SBT Jornal PE', 'tv jornal recife': 'SBT Jornal PE',
    'tv guararapes': 'Record Recife', 'tv tribuna recife': 'Band Tribuna PE',
    'tv aratu': 'SBT Aratu Bahia', 'tv rio sul': 'Globo Rio Sul',
    'tv tem bauru': 'Globo TEM Bauru', 'tv gazeta vitoria es': 'Globo Gazeta Vitória',
    'rbs caxias': 'Globo RBS Caxias do Sul', 'rbs passo fundo globo': 'Globo RBS Passo Fundo',
    'tv santa cruz bahia': 'Globo Santa Cruz Itabuna', 'tv cidade verde picos': 'SBT Cidade Verde Picos',
}
ANIME = re.compile(
    r'\b(?:animes?|dragon ?ball|naruto|one piece|bleach|death note|boruto|pokemon|digimon|'
    r'cavaleiros? do zodiaco|saint seiya|shurato|yu ?yu hakusho|yu ?gi ?oh|hunter x hunter|'
    r'sailor moon|evangelion|gundam|beyblade|blayblade|shaman king|samurai champloo|'
    r'shinzo|medabots?|sakura card captor|inuyasha|saiki kusuo|bakugan|patlabor|'
    r'planet survival|kimba|monster rancher|rayearth|hantaro|hamtaro|fly o pequeno guerreiro|'
    r'patrulha estelar|super campeoes|slam du[nc]k|samurai warrior|don dracula|musculo total)\b'
)


def categoria(grupo, nome):
    """Primeiro as marcas específicas, depois a categoria original."""
    ambos = grupo + ' ' + nome
    if nome in OUTRAS or nome in AFILIADAS or nome == 'tv nova juarez':
        return ABERTA
    if nome in ('tnt', 'prime box brazil'):
        return CINEMA
    if nome in ('arte 1', 'arte1', 'hgtv', 'travel box brazil', 'tlc', 'discovery tlc'):
        return VARIEDADES
    if nome in ('d p a fast', 'd a fast'):
        return INFANTIL
    if nome in ('manual do mundo', 'fitdance'):
        return MAIS24
    if 'relaxantes' in grupo:
        return PAUSA
    if nome == 'viva' or re.search(r'\b(?:novelas?|malhacao)\b', ambos):
        return NOVELAS24
    if re.search(r'\b24 ?h(?:oras)?\b', ambos) or grupo == 'canais pluto tv':
        if ANIME.search(ambos):
            return ANIMES24
        if 'shows' in grupo or re.match(r'24h musicas? ', nome):
            return SHOWS24
        if re.search(r'\b(?:south park|rick e morty|caverna do drag(?:ao)?|desenho)\b', nome):
            return DESENHOS24
        if re.search(r'\b(?:temporada|s\d{1,2})\b', nome) and ('marvel' in nome or 'dc comics' in nome):
            return SERIES24
        if re.search(r'\b(?:cinema|filmes?|cine|marvel|dc comics)\b', ambos):
            return FILMES24
        if re.search(r'\b(?:series?|sitcom|chaves|sai de baixo|a casa da raven|as visoes de raven|'
                     r'manual do ned|jaspion|lazy ?town|alf o eteimoso|familia dinossauros?)\b', ambos):
            return SERIES24
        if re.search(r'\b(?:desenhos?|kids|infantil|cartoons?)\b', grupo):
            return DESENHOS24
        return MAIS24
    if re.search(r'\b(?:a fazenda|reality|big brother|bbb)\b', ambos):
        return REALITY
    if re.search(r'\bufc\b', ambos):
        return UFC
    if re.search(r'\b(?:combate|lutas?|boxe|boxing|bjj|mma|wwe|jiu jitsu|grappling|pfl)\b', ambos):
        return LUTAS
    if re.search(r'\b(?:f ?1|formula (?:1|um)|formula e|motogp|stock car|nascar|indycar|'
                 r'band motor|automobilismo|acelerados|motorsport|velocidade)\b', ambos):
        return MOTOR
    if re.search(r'\b(?:nba|basquete|basketball|nbb)\b', ambos):
        return BASQUETE
    if 'premiere' in ambos:
        return PREMIERE
    if re.search(r'\b(?:news|noticias|jovem pan|cnn|cnbc|globonews|bandnews|recordnews|bloomberg)\b', ambos):
        return NOTICIAS
    if nome.startswith(('sportynet', 'nsports')):
        return ESPORTE
    if re.search(r'\b(?:futebol|libertadores|brasileirao|estadua[i]s|campeonato|futsal|serie b|'
                 r'liga dos campeoes|champions league|bundesliga|laliga|conmebol|flamengo ?tv|'
                 r'paramount \d+|disney \d+|hbo max \d+|goat|caze ?tv|ge ?tv|desimpedidos|guia de jogos|jogos de hoje|kings league|'
                 r'nordeste fc|furacao tv)\b', ambos) or (' x ' in nome and 'esportes' in grupo):
        return FUTEBOL
    if re.search(r'\b(?:sports?|esportes?|bandsports|sportv|espn|dazn|xsports|sportynet|'
                 r'nsports|fish tv|woohoo|prime video)\b', ambos):
        return ESPORTE
    if re.search(r'\b(?:infantis|infantil|kids|gloob|gloobinho|cartoon|tooncast|toonscast|'
                 r'babytv|cartoonito|ra tim bum|tvzyn)\b', ambos):
        return INFANTIL
    if re.search(r'\b(?:documentarios?|discovery|history|animal planet|national geographic|nat geo)\b', ambos):
        return DOCS
    if re.search(r'\b(?:religiosos?|gospel|evangelizar|aparecida|cancao nova|novo tempo|rede vida|'
                 r'igreja|rede super|boa vontade|universo tv|rit tv|pai eterno)\b', ambos):
        return FE
    if re.search(r'\b(?:musica|musicais|music|multishow|trace brazuca|bis|mtv)\b', ambos):
        return MUSICA
    if re.search(r'\b(?:filmes?|cinema|cine sky|hbo|telecine|megapix|tnt|space|tcm|warner|'
                 r'canal brasil|cinemax|sony|amc|axn|studio universal|universal channel)\b', ambos):
        return CINEMA
    if 'adult swim' in nome or 'silvio santos' in nome:
        return VARIEDADES
    if REDE.match(nome) or re.search(
            r'\b(?:abertos?|tv aberta|globo|sbt|record|band|redetv)\b', grupo):
        return ABERTA
    return VARIEDADES


RESOLUCOES = (
    (r'\b(?:1080p?|full ?hd|fhd|1920x1080)\b', 'FHD'),
    (r'\b(?:4k|2160p?|3840x2160)\b', '4K'),
    (r'\b(?:8k|4320p?)\b', '8K'), (r'\buhd\b', 'UHD'),
    (r'\b1080i\b', '1080i'), (r'\b(?:hd|720p?)\b', 'HD'),
    (r'\b(?:sd|480p?|576p?)\b', 'SD'),
)
QUALIDADE = [re.compile(p, re.I) for p, _ in RESOLUCOES]
CODEC = re.compile(r'\b(?:[hx][. ]?26[45]|hevc|avc)\b', re.I)
MARCAS = re.compile(r'(?<!\w)(?:24\s*h(?:oras)?|br[0-9]+|op[cç][aã]o \d+|backup \d+)\b|\[P\]', re.I)
REDE_NOMES = {'globo': 'Globo', 'sbt': 'SBT', 'record': 'Record', 'band': 'Band', 'redetv': 'RedeTV!'}
PRACAS = {
    'sao paulo': 'SP', 'rio de janeiro': 'RJ', 'rio grande do sul': 'RS', 'rio grande do norte': 'RN',
    'parana': 'PR', 'brasilia': 'Brasília', 'ceara': 'Ceará', 'goias': 'Goiás', 'belem': 'Belém',
    'sao luis': 'São Luís', 'goiania': 'Goiânia', 'ribeirao preto': 'Ribeirão Preto',
    'piaui': 'Piauí', 'paraiba': 'Paraíba', 'joao pessoa': 'João Pessoa', 'sergipe atalaia': 'Sergipe',
}
ALIAS_ABERTA = {
    'globo clube': 'Globo Clube Piauí', 'globo fronteira paulista': 'Globo Fronteira',
    'globo gazeta es': 'Globo Gazeta Vitória', 'globo diario mogi das cruzes': 'Globo Diário Mogi das Cruzes',
    'globo diario': 'Globo Diário Mogi das Cruzes', 'globo tapajos pa': 'Globo Tapajós Santarém',
    'globo gazeta alagoas': 'Globo Alagoas', 'globo bahia vitoria da conquista': 'Globo Sudoeste',
    'record nsc santa catarina': 'Record Santa Catarina',
    'globo pe asa branca': 'Globo Asa Branca', 'globo caruaru': 'Globo Asa Branca',
    'globo pernambuco': 'Globo Recife', 'globo pe': 'Globo Recife', 'globo nordeste': 'Globo Recife',
    'globo belo horizonte': 'Globo Minas', 'globo rede bahia': 'Globo Bahia',
    'globo rbs santa cruz': 'Globo RBS Santa Cruz do Sul', 'globo rj inter alto litoral': 'Globo Inter Alto Litoral',
    'globo inter cabugi rn': 'Globo Inter Cabugi', 'globo eptv central sao carlos sp': 'Globo EPTV São Carlos',
    'globo inter grande minas mg': 'Globo Inter Grande Minas', 'globo verdes mares ce': 'Globo Verdes Mares',
    'globo gazeta vitoria es': 'Globo Gazeta Vitória', 'globo gazeta sul es': 'Globo Gazeta Sul',
    'globo liberal belem': 'Globo Belém', 'globo integracao juiz de fora mg': 'Globo Integração Juiz de Fora',
    'globo mirante balsas maranhao': 'Globo Mirante Balsas', 'globo subae ba': 'Globo Subaé',
    'globo rbs caxias': 'Globo RBS Caxias do Sul', 'globo boa vista roraima': 'Globo Boa Vista',
    'globo bahia vdc': 'Globo Sudoeste', 'globo rio preto': 'Globo São José do Rio Preto',
    'globo tem sao jose do rio preto': 'Globo São José do Rio Preto',
    'globo santa cruz itabuna bahia': 'Globo Santa Cruz Itabuna',
    'globo bahia santa cruz': 'Globo Santa Cruz Itabuna',
    'globo oeste bahia': 'Globo Oeste', 'globo vang s j campos': 'Globo Vanguarda SJC',
    'globo vanguarda s j dos campos': 'Globo Vanguarda SJC', 'globo vang taubate': 'Globo Vanguarda Taubaté',
    'globo vanguarda tte': 'Globo Vanguarda Taubaté', 'globo acre rio branco': 'Globo Rio Branco',
    'globo macapa': 'Globo Macapá', 'globo rondonia': 'Globo RO', 'globo clube teresina': 'Globo Clube Piauí',
    'sbt jornal recife': 'SBT Jornal PE', 'sbt recife': 'SBT Jornal PE', 'sbt vtv campinas': 'SBT Campinas',
    'record guararapes': 'Record Recife', 'band tribuna recife': 'Band Tribuna PE',
}
ALIAS = {
    'globo news': 'GloboNews', 'record tv news': 'Record News', 'band tv news': 'BandNews',
    'band news': 'BandNews', 'band sports': 'BandSports', 'band tv sports': 'BandSports',
    'jovem pan': 'Jovem Pan News', 'x sports': 'XSports', 'ge tv': 'ge TV', 'getv': 'ge TV',
    'arte1': 'Arte 1', 'history channel': 'History', 'canal off': 'OFF', 'canal woohoo': 'Woohoo',
    'sony': 'Sony Channel', 'canal sony': 'Sony Channel', 'warner': 'Warner Channel',
    'discovery home healt': 'Discovery H&H', 'discovery home health': 'Discovery H&H',
    'discovery tlc': 'TLC', 'id investigacao discovery': 'ID', 'investigacao discovery': 'ID',
    'babytv': 'BabyTV', 'zoomoo': 'ZooMoo', 'dogtv': 'DogTV', 'curta': 'Curta!',
    'toonscast': 'Tooncast', 'food netwoork': 'Food Network',
    'cartoon netwoork': 'Cartoon Network', 'novelas globoplay': 'Globoplay Novelas',
    'tv evangelizar': 'Evangelizar', 'tv novo tempo': 'Novo Tempo', 'rit': 'RIT TV',
    'tv ra tim bum': 'TV Rá Tim Bum', 'universo tv': 'Rede Universo TV', 'formula 1 tv': 'Fórmula 1 TV',
    'as meninas super poderosas': 'As Meninas Superpoderosas', 'caverna do drag': 'Caverna do Dragão',
    'todo mundo odeia o cris': 'Todo Mundo Odeia o Chris', 'familia dinossauro': 'Família Dinossauros',
    'um maluco no peda': 'Um Maluco no Pedaço', 'chanpolin colorado': 'Chapolin Colorado',
    'netflix lutas': 'Netflix Lutas', 'rai': 'RAI', 'cazetv': 'CazéTV', 'caze tv': 'CazéTV',
}
SIGLAS = set(('tv amc hbo tnt tcm mtv axn sbt cnt bbb bjj ufc ppv nba nfl off cnn hgtv tlc id '
              'ge espn dazn eptv rbs rpc nsc tem sjc usa cnbc dc abc bis rit ws bbc dw tvz '
              'ac al ap am ba ce df es go ma mg ms mt pa pb pe pi pr rj rn ro rr rs sc se sp to').split())
GRAFIA = {
    'sportv': 'SporTV', 'bandsports': 'BandSports', 'bandnews': 'BandNews', 'globonews': 'GloboNews',
    'xsports': 'XSports', 'formula': 'Fórmula', 'premiere': 'Premiere', 'dazn': 'DAZN',
    'caze': 'Cazé', 'cazetv': 'CazéTV', 'goat': 'GOAT', 'h&h': 'H&H', 'gnt': 'GNT',
    'h2': 'H2', 'f1': 'F1', 'gt': 'GT', 'hbo': 'HBO', 'nsports': 'NSports', 'sky': 'SKY',
    'a&e': 'A&E', 'bm&c': 'BM&C', 'e!': 'E!', 'integracao': 'Integração',
    'sao': 'São', 'vitoria': 'Vitória', 'cancao': 'Canção', 'brasilia': 'Brasília', 'belem': 'Belém',
    'goiania': 'Goiânia', 'musicas': 'Músicas', 'musica': 'Música', 'parana': 'Paraná',
    'ceara': 'Ceará', 'serie': 'Série', 'series': 'Séries', 'brasileirao': 'Brasileirão',
    'amapa': 'Amapá', 'paraiba': 'Paraíba', 'anapolis': 'Anápolis', 'joao': 'João',
    'criciuma': 'Criciúma', 'florianopolis': 'Florianópolis', 'santarem': 'Santarém',
    'iguacu': 'Iguaçu', 'maringa': 'Maringá', 'luis': 'Luís', 'taubate': 'Taubaté',
    'goias': 'Goiás', 'jose': 'José', 'ribeirao': 'Ribeirão', 'uberlandia': 'Uberlândia',
    'maranhao': 'Maranhão', 'alagoas': 'Alagoas', 'piaui': 'Piauí', 'subae': 'Subaé',
    'tapajos': 'Tapajós', 'classico': 'Clássico', 'blayblade': 'Beyblade', 'zodiaco': 'Zodíaco',
    'eletronica': 'Eletrônica', 'forro': 'Forró', 'silvio': 'Silvio', 'pokemon': 'Pokémon',
}


def formatar(valor):
    def palavra(match):
        termo = match[0]
        p = termo.lower()
        if p in GRAFIA:
            return GRAFIA[p]
        if p in SIGLAS or re.fullmatch(r's\d+(e\d+)?', p):
            return termo.upper()
        if match.start() and p in ('a', 'as', 'o', 'os', 'e', 'de', 'do', 'da', 'dos', 'das', 'no', 'na', 'em', 'com', 'x'):
            return p
        return termo.capitalize() if termo.isupper() or termo.islower() else termo
    return re.sub(r'[\w&!]+', palavra, valor)


def nome_aberto(base):
    chave = normalizar(base)
    if chave in OUTRAS or chave in AFILIADAS:
        return OUTRAS.get(chave) or AFILIADAS[chave]
    rede = REDE.match(chave)
    if not rede:
        return formatar(base)
    marca = rede[1].replace(' ', '').replace('recordtv', 'record')
    praca = re.sub(r'\btv\b', ' ', chave[rede.end():])
    praca = re.sub(r'\binteg\b', 'integracao', praca)
    praca = ' '.join(praca.split())
    if marca == 'globo':
        praca = re.sub(r'^(?:rede )?amazonica ', '', praca)
    local = PRACAS.get(praca, formatar(praca))
    return ALIAS_ABERTA.get(marca + ' ' + praca, (REDE_NOMES[marca] + ' ' + local).strip())


def descrever(titulo, bloco, grupo):
    base = re.sub(r'[¹²³⁴⁵⁶⁷⁸⁹⁰*]', '', titulo)
    base = re.sub(r'^(?:BR|BRA|BRASIL)\s*[:|»⫸-]\s*', '', base, flags=re.I)
    qualidade = ''
    tvg = NOME_TVG.search(bloco.partition(b'\n')[0])
    for valor in (base, tvg[1].decode('utf-8', 'replace') if tvg else ''):
        for padrao, (_, rotulo) in zip(QUALIDADE, RESOLUCOES):
            if padrao.search(valor):
                qualidade = rotulo
                break
        if qualidade:
            break
    hevc = bool(re.search(r'(?:\b[hx][. ]?265|\bHEVC|\.265)\b', base, re.I))
    base = re.sub(r'\s+\.26[45]\b', ' ', base)
    for padrao in QUALIDADE:
        base = padrao.sub(' ', base)
    base = MARCAS.sub(' ', CODEC.sub(' ', base))
    base = re.sub(r'[\[\(]\s*[\]\)]', '', base)
    base = re.sub(r'\b0+([1-9]\d*)\b', r'\1', base)
    base = ' '.join(base.strip(' |:•_-').split())
    base = re.sub(r'^HBO\+$', 'HBO Plus', base, flags=re.I)
    base = base or titulo
    chave = normalizar(base)
    grupo_tipo = grupo + (' 24h' if re.search(r'\b24 ?h\b', normalizar(titulo)) else '')
    secao = categoria(grupo_tipo, chave)
    if secao == ABERTA:
        return nome_aberto(base), secao, qualidade, hevc
    if chave == 'mr bean' and secao == DESENHOS24:
        base = 'Mr. Bean Animado'
    base = re.sub(r'^NBA *\| *', 'NBA ', base, flags=re.I)
    base = re.sub(r'^(?:canal )?goat\b', 'GOAT', base, flags=re.I)
    base = re.sub(r'^caz[ée] ?tv\b', 'CazéTV', base, flags=re.I)
    base = re.sub(r'^(?:programa|especial)\s*-\s*', '', base, flags=re.I)
    base = re.sub(r'^prime video jogo ', 'Prime Video ', base, flags=re.I)
    base = re.sub(r'^conmebol paramount', 'Paramount', base, flags=re.I)
    base = re.sub(r'\s*\(Eventos\)$', '', base, flags=re.I)
    base = re.sub(r'^a fazenda (?:18|camera) ', 'A Fazenda ', base, flags=re.I)
    base = re.sub(r'^cam (\d+): a fazenda$', r'A Fazenda \1', base, flags=re.I)
    base = re.sub(r'^(?:cam 7: )?a fazenda mosaico$', 'A Fazenda Mosaico', base, flags=re.I)
    base = re.sub(r'^(DC Comics|Marvel)\s*-\s*', r'\1 · ', base, flags=re.I)
    base = re.sub(r'\b(\d+) temporada$', r'S\1', base, flags=re.I)
    base = re.sub(r'\btemporada (\d+)$', r'S\1', base, flags=re.I)
    base = re.sub(r'\bS(\d)\b', r'S0\1', base, flags=re.I)
    return ALIAS.get(normalizar(base), formatar(base)), secao, qualidade, hevc


PRIORIDADE = {rotulo: i for i, (_, rotulo) in enumerate(RESOLUCOES)}
# O número no controle acompanha a ordem da lista. Falta de um canal não
# cria um item fictício. As demais praças vêm depois dos destaques.
ORDEM = {
    ABERTA: ('globo', 'sbt', 'record recife', 'band sp', 'redetv', 'globo asa branca',
             'globo recife', 'sbt jornal pe', 'band tribuna pe', 'globo nacional', 'sbt simples',
             'sbt 4k', 'tv cultura', 'tv brasil', 'tv gazeta', 'rede brasil', 'futura',
             'rede cnt', 'tv diario', 'canal rural', 'canal do boi', 'agromais', 'terra viva',
             'globo sp', 'sbt sp', 'record sp', 'band', 'globo rj', 'sbt rj', 'record rj', 'band rj'),
    ESPORTE: ('sportv', 'sportv 2', 'sportv 3', 'sportv 4', 'espn', 'espn 2',
              'espn 3', 'espn 4', 'espn 5', 'espn 6', 'bandsports', 'xsports'),
    FUTEBOL: ('ge tv', 'cazetv', 'cazetv 1', 'goat 1', 'nosso futebol 1', 'jogos de hoje'),
    PREMIERE: ('premiere clubes',), UFC: ('ufc', 'ufc fight pass'), LUTAS: ('combate',),
    MOTOR: ('formula 1 tv',), BASQUETE: ('nba tv',),
    NOTICIAS: ('globonews', 'cnn brasil', 'bandnews', 'record news', 'sbt news', 'jovem pan news'),
    DOCS: ('discovery channel', 'animal planet', 'history', 'discovery science', 'discovery turbo'),
    CINEMA: ('megapix', 'tnt', 'cinemax', 'hbo', 'hbo 2', 'telecine premium', 'telecine pipoca'),
    INFANTIL: ('cartoon network', 'gloob', 'discovery kids', 'cartoonito', 'gloobinho'),
    NOVELAS24: ('globoplay novelas', 'viva', 'tnt novelas', 'sbt novelas'),
    ANIMES24: ('dragon ball', 'naruto', 'one piece', 'os cavaleiros do zodiaco', 'pokemon'),
}


def natural(chave):
    return re.sub(r'\d+', lambda m: m[0].zfill(6), chave)


@dataclass(frozen=True)
class Canal:
    bloco: bytes
    fonte: str
    nome: str
    secao: str
    qualidade: str
    hevc: bool

    @property
    def chave(self):
        return normalizar(self.nome)

    @property
    def ordem(self):
        # Resolução anunciada vem antes de codec e de origem. Não se infere
        # resolução a partir do nome do servidor ou da extensão da URL.
        globo_4k = self.chave == 'globo' and self.qualidade == '4K'
        # Prefira os metadados da praça exata quando houver dois nomes locais equivalentes.
        recife = self.chave == 'globo recife' and 'recife' not in normalizar(campos(self.bloco)[1])
        sem_logo = not re.search(rb'tvg-logo="[^"]+"', self.bloco.partition(b'\n')[0], re.I)
        return (not globo_4k, PRIORIDADE.get(self.qualidade, len(PRIORIDADE)), self.hevc,
                recife, sem_logo, ORDEM_FONTE.index(self.fonte))

    @property
    def rotulo(self):
        return (self.nome + ' ' + self.qualidade).strip()

    @property
    def posicao(self):
        if self.secao == ABERTA and self.chave == 'sbt':
            if self.qualidade == '4K':
                return 'sbt 4k'
            if not self.qualidade and campos(self.bloco)[1].strip().upper() == 'SBT':
                return 'sbt simples'
        return self.chave


def ordenar(canal, chave):
    prioridades = ORDEM.get(canal.secao, ())
    if chave in prioridades:
        return 0, prioridades.index(chave), ''
    if canal.secao == ABERTA:
        marca = chave.split(' ')[0]
        if marca not in FAMILIAS:
            return 1, 0, natural(chave)
        return 2 if REGIAO.search(chave) else 3, FAMILIAS.index(marca), natural(chave)
    return 1, 0, natural(chave)


def grade(unicos):
    """Uma ficha por estação, sem descartar um sinal distinto por ter nome igual."""
    por_canal = defaultdict(list)
    for canal in unicos.values():
        por_canal[canal.secao, canal.chave].append(canal)

    frente = []
    reservas = []
    for (secao, chave), opcoes in por_canal.items():
        opcoes.sort(key=lambda c: c.ordem)
        principal = opcoes[0]
        frente.append((secao, ordenar(principal, chave), principal, principal.rotulo))
        vistos = {principal.posicao}
        for c in opcoes[1:]:
            # O sinal sem sufixo e o 4K do SBT também ficam na TV aberta.
            if c.posicao != chave and c.posicao not in vistos:
                frente.append((secao, ordenar(c, c.posicao), c, c.rotulo))
                vistos.add(c.posicao)
            else:
                reservas.append(c)
    # As cinco teclas principais acompanham a oferta da revisão. Se uma
    # praça desaparecer, a próxima afiliada da mesma rede assume o lugar.
    frente.sort(key=lambda item: item[:2])
    usadas = set()
    for rede in FAMILIAS:
        for i, (secao, _, canal, titulo) in enumerate(frente):
            if secao == ABERTA and canal.chave.split(' ')[0] == rede:
                usadas.add(i)
                yield secao, canal, titulo
                break
    for i, (secao, _, canal, titulo) in enumerate(frente):
        if i not in usadas:
            yield secao, canal, titulo

    # Um só local de consulta por nome, fora da navegação normal.
    # Mesmo nome, mas outro codec, servidor, resolução ou opção de reprodução.
    repeticoes = Counter()
    for c in sorted(reservas, key=lambda c: (natural(c.chave), c.ordem)):
        titulo = c.rotulo + (' HEVC' if c.hevc else '')
        repeticoes[c.chave] += 1
        yield RESERVAS, c, f'{titulo} · Alt {repeticoes[c.chave]}'


def organizar(unicos, saida):
    totais = Counter()
    nomes = set()
    abertas = set()
    inicio = []
    for numero, (secao, canal, titulo) in enumerate(grade(unicos), 1):
        if secao == ABERTA:
            abertas.add(canal.chave)
            # Alguns players não exibem tvg-chno ou ordenam alfabeticamente.
            titulo = f'{numero:03d} · {titulo}'
            if numero <= 15:
                inicio.append(titulo)
        if (secao, titulo) in nomes:
            raise ValueError('Nome repetido na mesma aba')
        nomes.add((secao, titulo))
        totais[secao] += 1
        saida.write(apresentar(canal.bloco, secao, numero, titulo))
    if not abertas:
        raise ValueError('Nenhuma emissora aberta reconhecida')
    return totais, abertas, inicio


def conferir(path, unicos, totais, vod, bytes_vod):
    """Releia o arquivo pronto. Cada sinal aparece uma vez e o VOD é idêntico."""
    faltam = set(unicos)
    pos = 0
    with path.open('rb') as f:
        blocos = ler(f)
        if next(blocos) != b'#EXTM3U\n':
            raise ValueError('Cabeçalho M3U inválido')
        tamanho_grade = len(b'#EXTM3U\n')
        for secao, total in totais.items():
            for _ in range(total):
                pos += 1
                bloco = next(blocos)
                tamanho_grade += len(bloco)
                cab = bloco.partition(b'\n')[0]
                g = GRUPO.search(cab)
                if not g or g[1] != secao.encode() or f'tvg-chno="{pos}"'.encode() not in cab:
                    raise ValueError(f'Categoria ou número inválido no canal {pos}')
                _, titulo = campos(bloco)
                if exclusao(bloco, grupo_bloco(bloco), re.sub(r'^\d+ · ', '', titulo)):
                    raise ValueError(f'Classificação incompatível na posição {pos}')
                chave = sinal(bloco)
                if chave not in faltam:
                    raise ValueError(f'Sinal repetido ou modificado na posição {pos}')
                faltam.remove(chave)
                if any(m[2] != g[1] for m in EXTGRP.finditer(bloco)):
                    raise ValueError('O player receberia dois grupos para o mesmo canal')
        if faltam:
            raise ValueError('Faltam sinais alternativos')
        # ler() consumiu a primeira linha seguinte. Reposicione no começo do VOD.
        del blocos
        if tamanho_grade + bytes_vod != path.stat().st_size:
            raise ValueError('Tamanho da grade ou VOD divergente')
        f.seek(tamanho_grade)
        vod.seek(0)
        while trecho := vod.read(1024 * 1024):
            if trecho != f.read(len(trecho)):
                raise ValueError('O VOD mudou na gravação')


def gerar(root, destino):
    root, destino = Path(root), Path(destino)
    if destino.resolve() in {(root / nome).resolve() for nome in FONTES}:
        raise ValueError('A saída deve ser separada das origens.')
    retiradas = Counter()
    recebidas = 0
    unicos = {}
    sob_demanda = 0
    grupos_vod = Counter()
    origens_tv = Counter()
    grupos_removidos = Counter()
    with tempfile.TemporaryDirectory(dir=destino.parent) as pasta, tempfile.TemporaryFile() as vod:
        for fonte in FONTES:
            total = 0
            with (root / fonte).open('rb') as entrada:
                blocos = ler(entrada)
                next(blocos)
                for b in blocos:
                    total += 1
                    grupo = grupo_bloco(b)
                    if not ao_vivo(fonte, grupo, b):
                        vod.write(b if b.endswith(b'\n') else b + b'\n')
                        sob_demanda += 1
                        grupos_vod[grupo] += 1
                        continue
                    origens_tv[fonte] += 1
                    titulo = campos(b)[1]
                    motivo = exclusao(b, grupo, titulo)
                    if motivo:
                        retiradas[motivo] += 1
                        grupos_removidos[grupo] += 1
                        continue
                    canal = Canal(b, fonte, *descrever(titulo, b, grupo))
                    chave = sinal(b)
                    if chave in unicos:
                        retiradas['copias'] += 1
                        if unicos[chave].ordem <= canal.ordem:
                            continue
                    unicos[chave] = canal
            if not total:
                raise ValueError(f'{fonte} sem entradas. A publicação anterior permanece disponível.')
            recebidas += total
            print(f'{fonte} | {total} entradas', flush=True)

        novo = Path(pasta) / 'MickagoolTV.m3u'
        bytes_vod = vod.tell()
        with novo.open('wb') as saida:
            saida.write(b'#EXTM3U\n')
            totais, abertas, inicio = organizar(unicos, saida)
            vod.seek(0)
            shutil.copyfileobj(vod, saida)
        conferir(novo, unicos, totais, vod, bytes_vod)
        quantidade = totais.total() + sob_demanda
        if quantidade + retiradas.total() != recebidas:
            raise ValueError('Contagem das nove fontes divergente')
        print('Primeiras posições | ' + ' / '.join(inicio))
        print(f'TV aberta | {len(abertas)} nomes distintos de emissoras e afiliadas')
        print('Grade |', dict(totais))
        print('TV lida por fonte |', dict(origens_tv))
        print('Retiradas |', dict(retiradas))
        print('Grupos retirados |', dict(grupos_removidos))
        print('Grupos sob demanda a conferir |', {
            g: n for g, n in grupos_vod.items()
            if TV.match(g) or ABA_ADULTA.fullmatch(g) or EXPLICITO.search(g)
            or re.search(r'\b(?:adultos|24h|area do cliente|radio|radios|usa|latinos|mexico)\b', g)
        })
        print(f'VOD preservado | {sob_demanda} entradas | {bytes_vod} bytes')
        print(f'{len(FONTES)} playlists | {recebidas} lidas | {totais.total()} ao vivo | {quantidade} conferidas')
        novo.replace(destino)
        return quantidade


if __name__ == '__main__':
    import sys
    gerar(ROOT, Path(sys.argv[1]))
