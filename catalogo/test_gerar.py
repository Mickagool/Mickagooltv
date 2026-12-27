import tempfile
import unittest
from pathlib import Path
import gerar as g


class Grade(unittest.TestCase):
    def test_nove_fontes(self):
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
                originais[nome]=('#EXTM3U\r\n'+linha+corpo).encode()
                (root/nome).write_bytes(originais[nome])
            g.gerar(root)
            out=root/'catalogo'
            self.assertEqual(len(list((out/'listas').glob('*.m3u'))),9)
            grade=(out/'tv-aberta.m3u').read_bytes()
            with (out/'tv-aberta.m3u').open('rb') as f:
                blocos=g.ler(f)
                next(blocos)
                self.assertEqual([g.campos(b)[1] for b in blocos],[itens[i][1] for i in [1,4,3,2,0]])
            self.assertEqual(grade.count(b'#EXTVLCOPT:'),5)
            self.assertEqual((out/'canais.m3u').read_bytes().count(b'#EXTINF:'),7)
            for nome,arquivo in originais.items():
                self.assertEqual((root/nome).read_bytes(),arquivo)
                self.assertIn(arquivo.split(b'\n',2)[2],(out/'listas'/g.FONTES[nome]).read_bytes())
            (root/'Filmes-Series.m3u8').write_bytes(b'')
            with self.assertRaises(ValueError):
                g.gerar(root)
            self.assertEqual(grade,(out/'tv-aberta.m3u').read_bytes())

    def test_sem_descarte(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=root/'Canais.m3u8'
            item=b'#EXTINF:-1 group-title="Canais | Globo",Globo HD\nhttps://example.org/canal.m3u8\n'
            src.write_bytes(b'#EXTM3U\n'+item+item.rstrip())
            with tempfile.TemporaryFile() as resto:
                total=g.processar(src,root/'grade.m3u',[],resto,g.Counter())
            self.assertEqual(total,(2,2,2))
