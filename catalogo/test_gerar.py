from contextlib import redirect_stdout
import io
import tempfile
import unittest
from pathlib import Path
import gerar as g


class Grade(unittest.TestCase):
    def test_unica(self):
        itens = [('Canais | Abertos','SBT'),('Canais | Rede Globo','Globo Recife HD'),
                 ('Canais | Band','Band TV Tribuna Recife'), ('Canais | Record TV','Record Recife HD'),
                 ('Canais | Rede SBT','SBT Jornal (PE) HD'), ('Canais | Notícias','Globo News'),
                 ('Canais | Filmes','Canal Brasil HD'), ('Filmes','Globo Recife HD'), ('Séries','SBT')]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            originais={}
            for i,(nome,(grupo,titulo)) in enumerate(zip(g.FONTES,itens,strict=True)):
                linha=f'#EXTINF:-1 tvg-id="original" group-title="{grupo}",{titulo}\r\n'
                corpo=f'#EXTVLCOPT:http-user-agent=Player\r\nhttp://example.org/{i}.ts?x=1&y=2\r\n'
                item=(linha+corpo).encode()
                originais[nome]=b'#EXTM3U\r\n'+(item*2 if i==1 else item).rstrip(b'\n')
                (root/nome).write_bytes(originais[nome])
            destino=root/'MickagoolTV.m3u'
            self.assertEqual(g.gerar(root,destino),9)
            grade=destino.read_bytes()
            with destino.open('rb') as f:
                blocos=g.ler(f)
                next(blocos)
                itens_saida = list(blocos)
                self.assertEqual([g.grupo_bloco(b) for b in itens_saida[:5]], ['01 tv aberta'] * 5)
                self.assertEqual([g.midia(b).split(b'/')[-1] for b in itens_saida],
                                 [f'{i}.ts?x=1&y=2'.encode() for i in [1,0,3,2,4,5,6,7,8]])
                self.assertEqual([g.campos(b)[1] for b in itens_saida[-2:]], ['Globo Recife HD', 'SBT'])
            self.assertEqual(grade.count(b'#EXTVLCOPT:'),9)
            self.assertEqual(grade.count(b'#EXTM3U'),1)
            for nome,arquivo in originais.items():
                self.assertEqual((root/nome).read_bytes(),arquivo)
                self.assertIn(arquivo.split(b'\n',2)[2].split(b'#EXTINF')[0],grade)
            (root/'Filmes-Series.m3u8').write_bytes(b'')
            with self.assertRaises(ValueError):
                g.gerar(root,destino)
            self.assertEqual(grade,destino.read_bytes())

    def test_so_pornografia(self):
        def retirar(grupo,nome):
            bloco=f'#EXTINF:-1 group-title="{grupo}",{nome}\nhttps://example.org/video.ts\n'.encode()
            gpo=g.grupo_bloco(bloco)
            return g.pornografia(bloco,gpo,g.TV.match(gpo))
        for grupo,titulo in [('Z - CANAIS: ADULTOS ⛔', 'Canal oculto'),
                             ('Canais | Adultos +18','[+18] ADULTO 01'),
                             ('Canais ⫸ Adultos','MyCamTV HD'),('Adultos | Hetero','XXX 24h'),
                             ('Adultos | LGBT','24h-XXX'),('Canais | XXX +18 - Privacy','Canal 3'),
                             ('Canais | XXX +18 - OnlyFans','Canal 5'),('Canais | XXX +18','Canal 6'),
                             ('Canais | Variedades','SEXY HOT HD'),('Canais | Outros','PLAYBOY SD')]:
            with self.subTest(grupo=grupo,titulo=titulo):
                self.assertTrue(retirar(grupo,titulo))
        for grupo,titulo in [('Canais | Variedades','Adult Swim FHD'),('Canais | Adultos','TV Terror HD'),
                             ('Canais | Terror +18','Medo TV'),('Filmes | Ação','xXx: Reativado'),
                             ('Canais | Suspense','Venus do Cinema'),('Adultos | Terror','Cine Terror'),
                             ('Canais | USA Music','Stingray POP Adult'),('A Fazenda 18','Câmera 02'),
                             ('Comédia','A Arte de Ser Adulto'),('Canais | Abertos','SBT'),
                             ('Séries LGBT','Série S01E18'),('Canais | Esportes','HBO MAX 18')]:
            with self.subTest(grupo=grupo,titulo=titulo):
                self.assertFalse(retirar(grupo,titulo))

    def test_saida_limpa(self):
        with tempfile.TemporaryDirectory() as pasta:
            root=Path(pasta)
            exemplo=(b'#EXTM3U\n#EXTINF:-1 group-title="Canais | Globo",Globo Recife HD\nhttp://example.org/globo.ts\n'
                     b'#EXTINF:-1 group-title="Canais | Adultos",SEXTREME HD\n#EXTVLCOPT:foo=1\nhttp://example.org/p.ts\n'
                     b'#EXTINF:-1,Tema\n#EXTGRP:Canais | XXX +18\nhttp://example.org/q.ts\n'
                     b'#EXTINF:-1 group-title="Filmes | Terror +18",Horror\nhttp://example.org/terror.mp4\n')
            for fonte in g.FONTES:
                (root/fonte).write_bytes(exemplo)
            saida=root/'final.m3u'
            self.assertEqual(g.gerar(root,saida),10)
            dados=saida.read_bytes()
            self.assertNotIn(b'Adultos',dados)
            self.assertNotIn(b'#EXTVLCOPT',dados)
            self.assertNotIn(b'XXX',dados)
            self.assertEqual(dados.count(b'/terror.mp4'),9)
            self.assertEqual(dados.count(b'/globo.ts'),1)
            self.assertTrue(all((root/f).read_bytes()==exemplo for f in g.FONTES))


def item(titulo, grupo, caminho, opcoes='', atributos=''):
    return (f'#EXTINF:-1 {atributos} group-title="{grupo}",{titulo}\n'
            f'{opcoes}https://example.org/{caminho}\n').encode()


class AoVivo(unittest.TestCase):
    def montar(self, registros, demais=None):
        with tempfile.TemporaryDirectory() as pasta, redirect_stdout(io.StringIO()):
            root = Path(pasta)
            if demais is None:
                demais = [registros[0]] * (len(g.FONTES) - 1)
            for nome, dados in zip(g.FONTES, [b''.join(registros)] + demais, strict=True):
                (root / nome).write_bytes(b'#EXTM3U\n' + dados)
            destino = root / 'final.m3u'
            qtd = g.gerar(root, destino)
            with destino.open('rb') as f:
                blocos = g.ler(f)
                self.assertEqual(next(blocos), b'#EXTM3U\n')
                saida = list(blocos)
            self.assertEqual(qtd, len(saida))
            return saida

    def test_print_e_atalhos(self):
        canais = [('Globo 4K', 'UHD 4K'), ('SBT FHD', 'Rede SBT'), ('Record Recife HD', 'Record'),
                  ('Band SP FHD', 'Band'), ('REDE TV FHD', 'Abertos'), ('Globo TV Asa Branca FHD', 'Globo'),
                  ('SBT', 'SBT'), ('SBT 4K', 'UHD 4K'), ('GLOBO TV RECIFE FHD', 'Globo Nordeste'),
                  ('Globo HD', 'Rede Globo'), ('SBT Jornal (PE) HD', 'Rede SBT'), ('SBT SD', 'SBT')]
        registros = [item(t, 'Canais ⫸ ' + gr, f'live/{i}.ts') for i, (t, gr) in enumerate(canais)]
        registros += [item(f'Globo Cidade {i} FHD', 'Canais | Globo', f'live/g{i}.ts') for i in range(105)]
        saida = self.montar(registros + list(reversed(registros)))
        titulos = [g.campos(b)[1] for b in saida]
        self.assertEqual(titulos[:5], ['001 · Globo 4K', '002 · SBT FHD', '003 · Record Recife HD',
                                      '004 · Band SP FHD', '005 · RedeTV! FHD'])
        self.assertIn('006 · Globo Asa Branca FHD', titulos)
        self.assertTrue(any(t.endswith('· SBT') for t in titulos))
        self.assertTrue(any(t.endswith('· SBT 4K') for t in titulos))
        self.assertEqual(len(saida), len(registros))
        self.assertEqual({g.midia(b) for b in registros}, {g.midia(b) for b in saida})
        self.assertEqual(sum(g.grupo_bloco(b) == '01 tv aberta' for b in saida), 115)
        self.assertEqual({g.grupo_bloco(b) for b in saida}, {'01 tv aberta', '99 sinais alternativos'})
        for i, b in enumerate(saida, 1):
            self.assertIn(f'tvg-chno="{i}"'.encode(), b)

    def test_perfis_de_tv_e_vod(self):
        permitidos = [item('Globo Recife HD', 'Canais | Rede Globo', 'live/1.ts'),
                      item('Adult Swim FHD', 'Canais | Variedades', 'live/2.ts'),
                      item('TV Terror HD', 'Canais | Adultos', 'live/3.ts'),
                      item('A Fazenda 18', 'A Fazenda 18', 'live/4.ts'),
                      item('HBO MAX 18', 'Canais | Esportes', 'live/5.ts')]
        fora = ['Z - CANAIS: ADULTOS ⛔', 'Canais | Argentina', 'Canais | Latinos',
                'Canais | Mexico', 'Canais | Colombia', 'Canais | USA Music', 'Canais | Equador',
                'Canais | Paraguay', 'Canais ⫸ Rádios', 'Rádios FM ✨', '🛡️ Área do Cliente', 'Canais | XXX']
        remover = [item('Canal', grupo, f'live/b{i}.ts') for i, grupo in enumerate(fora)]
        remover.extend([item('MX: Televisa', 'Canais | Variedades', 'live/mx.ts'),
                        item('Anônimo', 'Canais | Variedades', 'live/ad.ts', atributos='tvg-name="Sexy Hot HD"'),
                        item('Anônimo', 'Canais | Variedades', 'live/a.ts', '#EXTGRP:Z - CANAIS: ADULTOS ⛔\n')])
        vod = [item('xXx: Reativado', 'Filmes | Ação', 'movie/1.mp4'),
               item('México', 'Séries | Mexicanas', 'series/1.mkv?canal=a,b'),
               item('Luta 18', 'Lutas UFC⚡PLUS', 'movie/2.mp4'),
               item('Terror 18', 'Filmes | Terror +18', 'movie/3.mp4'),
               item('Episódio S01E02', 'Séries | Globo', 'series/2.m3u8')]
        resultado = self.montar(permitidos + remover + vod + vod)
        self.assertEqual(len(resultado), len(permitidos) + 2 * len(vod))
        self.assertEqual(resultado[len(permitidos):], vod + vod)
        self.assertEqual({g.midia(b) for b in resultado[:5]}, {g.midia(b) for b in permitidos})

    def test_apenas_copias_e_prioridade_1080p(self):
        comum = 'tvg-id="exemplo" tvg-logo="https://example.org/logo,a.png" tvg-chno="88"'
        itens = [item('SBT 720p', 'Canais | SBT', 'live/sbt.ts?a=1', atributos=comum),
                 item('SBT 1080p [H265]', 'Canais | Abertos', 'live/sbt.ts?a=2',
                      '#EXTVLCOPT:http-user-agent=TV\n', comum),
                 item('SBT 1080p [H265]', 'Canais | SBT', 'live/sbt.ts?a=2',
                      '#EXTVLCOPT:http-user-agent=Outro\n', comum),
                 item('SBT 720p', '', 'live/sbt.ts?a=1', '#EXTGRP:Canais | SBT\n', comum),
                 item('SBT 720p', '', 'live/sbt.ts?a=3', '#EXTGRP:Canais | SBT\n', comum)]
        saida = self.montar(itens)
        self.assertEqual(len(saida), 4)
        self.assertEqual(g.campos(saida[0])[1], '001 · SBT FHD')
        self.assertEqual({g.sinal(b) for b in saida}, {g.sinal(b) for b in itens})
        self.assertIn(b'tvg-id="exemplo"', saida[0])
        self.assertIn(b'logo,a.png', saida[0])
        self.assertNotIn(b'tvg-chno="88"', b''.join(saida))
        self.assertNotIn(b'#EXTGRP:Canais', b''.join(saida))

    def test_cada_canal_na_sua_aba(self):
        casos = [
            ('Band TV Sports FHD', 'Rede Band', g.ESPORTE), ('SBT NEWS', 'SBT', g.NOTICIAS),
            ('GloboNews', 'Globo', g.NOTICIAS), ('Fórmula 1 TV', 'Esportes Especiais', g.MOTOR),
            ('Combate 4K', 'UHD 4K', g.LUTAS), ('UFC Fight Pass 2', 'Esportes', g.UFC),
            ('Canal GOAT 01', 'Esportes', g.FUTEBOL), ('Premiere Clubes FHD', 'Premiere', g.PREMIERE),
            ('24H-Samurai Champloo', 'Desenhos 24h', g.ANIMES24),
            ('24H-Pica-Pau', 'Desenhos 24h', g.DESENHOS24), ('24H-Friends S01', 'Series 24h', g.SERIES24),
            ('Cine: Rambo', 'Cinema 24h', g.FILMES24), ('SBT+ Novelas', 'SBT+', g.NOVELAS24),
            ('Terra Viva HD', 'Abertos', g.ABERTA), ('Discovery Kids', 'Infantil', g.INFANTIL),
            ('A Fazenda 18', 'Reality Show', g.REALITY), ('Record TV News', 'Rede Record', g.NOTICIAS),
        ]
        for titulo, grupo, secao in casos:
            with self.subTest(titulo=titulo):
                b = item(titulo, 'Canais | ' + grupo, 'live/x.ts')
                self.assertEqual(g.descrever(titulo, b, g.grupo_bloco(b))[1], secao)

    def test_sinal_igual_em_abas_distintas(self):
        entradas = [item('SBT FHD', 'Canais | Abertos', 'live/s.ts'),
                    item('SBT', 'Canais | SBT', 'live/s.ts'),
                    item('Globo Nordeste FHD', 'Canais | Globo', 'live/pe.ts'),
                    item('Globo Recife FHD', 'Canais | Globo', 'live/pe2.ts'),
                    item('Globo RJ FHD', 'Canais | Globo', 'live/rj.ts')]
        saida = self.montar(entradas)
        self.assertEqual(len(saida), 4)
        self.assertEqual([g.grupo_bloco(b) for b in saida], ['01 tv aberta'] * 3 + ['99 sinais alternativos'])
        self.assertEqual(g.midia(saida[0]), b'https://example.org/live/pe2.ts')

