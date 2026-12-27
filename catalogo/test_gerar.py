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
