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
            self.assertEqual(g.gerar(root,destino),10)
            grade=destino.read_bytes()
            with destino.open('rb') as f:
                blocos=g.ler(f)
                next(blocos)
                self.assertEqual([g.campos(b)[1] for b in blocos],[itens[i][1] for i in [1,4,3,2,0,1,5,6,7,8]])
            self.assertEqual(grade.count(b'#EXTVLCOPT:'),10)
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
        for grupo,titulo in [('Canais | Adultos +18','[+18] ADULTO 01'),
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
            self.assertEqual(g.gerar(root,saida),18)
            dados=saida.read_bytes()
            self.assertNotIn(b'Adultos',dados)
            self.assertNotIn(b'#EXTVLCOPT',dados)
            self.assertNotIn(b'XXX',dados)
            self.assertEqual(dados.count(b'/terror.mp4'),9)
            self.assertEqual(dados.count(b'/globo.ts'),9)
            self.assertTrue(all((root/f).read_bytes()==exemplo for f in g.FONTES))
