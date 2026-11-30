"""App mobile — gestão e histórico dos Cursos (/api/mobile/v1/m/cursos/gestao/..., /historico/).

Transação desfeita no fim; comprovantes em memória (InMemoryStorage); WhatsApp SEMPRE mockado
(``core.evolution.enviar_texto`` e ``cursos.cobranca.mandar``) — e o envio de verdade só sairia no
commit, que nunca acontece aqui. A cobrança usa uma capacitação atribuída só a usuários ZZ, num
setor ZZ com grupo falso: a prévia e a gravação não tocam loja real.
"""
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings
from django.core.cache import caches

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client
from django.utils import timezone

from core.models import Notification
from cursos.models import AtribuicaoCurso, CobrancaWhatsapp, Comprovante, ConfiguracaoCursos, Curso, GrupoWhatsappLoja
from users.models import Sector

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/cursos'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


memoria = InMemoryStorage()
Comprovante._meta.get_field('arquivo').storage = memoria

for nome in settings.CACHES:
    caches[nome].clear()

_patches = [
    mock.patch('cursos.cobranca.disparar_se_esta_na_hora', return_value=False),
    mock.patch('core.evolution.enviar_texto', return_value=(True, 'dublê')),
    mock.patch('api_mobile.push._enfileirar'),
]
for p in _patches:
    p.start()
mandar = mock.patch('cursos.cobranca.mandar', return_value={'enviados': 0, 'falhas': 0})
mandar_mock = mandar.start()

marcador = transaction.atomic()
marcador.__enter__()
try:
    hoje = timezone.localdate()
    setor = Sector.objects.create(name='ZZ Loja Cursos Gestão')

    def novo(apelido, hierarquia='PADRAO', **kw):
        return User.objects.create_user(
            username=f'zzcg.{apelido}', email=f'zzcg.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZCg{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia, **kw)

    colab = novo('colab')
    colab2 = novo('colabdois')
    gestor = novo('gestor', 'SUPERVISOR')
    cfg = ConfiguracaoCursos.get()
    cfg.gestores.add(gestor)

    def arquivo(nome='print.png'):
        return SimpleUploadedFile(nome, b'x' * 100, content_type='image/png')

    capac = Curso.objects.create(tipo=Curso.CAPACITACAO, titulo='ZZ Capacitação Gestão', prazo=hoje + timedelta(days=5), publicado=True)
    AtribuicaoCurso.objects.create(curso=capac, colaborador=colab)
    AtribuicaoCurso.objects.create(curso=capac, colaborador=colab2)
    encerrado = Curso.objects.create(tipo=Curso.CAPACITACAO, titulo='ZZ Capacitação Encerrada', prazo=hoje - timedelta(days=2), publicado=True)
    AtribuicaoCurso.objects.create(curso=encerrado, colaborador=colab)
    env_enc = Comprovante.objects.create(curso=encerrado, colaborador=colab, arquivo=arquivo(), nome_original='a.png', tamanho=100,
                                         status=Comprovante.APROVADO)
    env1 = Comprovante.objects.create(curso=capac, colaborador=colab, arquivo=arquivo(), nome_original='c1.png', tamanho=100)
    env2 = Comprovante.objects.create(curso=capac, colaborador=colab2, arquivo=arquivo(), nome_original='c2.png', tamanho=100)

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'plataforma': 'ios',
                                                   'dispositivo': 'ZZ'}, content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

    cc, cg = entrar(colab), entrar(gestor)

    print('== ACESSO ==')
    t('colaborador: 403 na lista de cursos da gestão', cc.get(f'{M}/gestao/cursos/').status_code == 403)
    t('colaborador: 403 na cobrança', cc.get(f'{M}/gestao/cobrar/').status_code == 403)
    t('colaborador: 403 ao revisar', cc.post(f'{M}/gestao/comprovantes/{env1.pk}/revisar/', {'acao': 'aprovar'},
                                              content_type='application/json').status_code == 403)
    t('colaborador: 403 no analítico', cc.get(f'{M}/historico/{encerrado.pk}/').status_code == 403)
    r = cg.get(f'{M}/gestao/cursos/')
    t('gestor: lista de cursos com rascunhos', r.status_code == 200 and any(c['id'] == capac.pk for c in r.json()['cursos'])
      and r.json().get('superadmin') is False, r.content[:200])

    print('\n== PUBLICAR / EDITAR (curso_form) ==')
    r = cg.post(f'{M}/gestao/cursos/', {'tipo': 'FOCO', 'titulo': 'ZZ Curso Novo App', 'link': 'https://exemplo-teste.local/c',
                                         'orientacoes': 'Faça', 'prazo': (hoje + timedelta(days=9)).isoformat(),
                                         'competencia': hoje.strftime('%Y-%m'), 'publicado': False}, content_type='application/json')
    novo_id = (r.json().get('curso') or {}).get('id')
    c_novo = Curso.objects.filter(pk=novo_id).first()
    t('publicar: 201 rascunho', r.status_code == 201 and c_novo and not c_novo.publicado and c_novo.criado_por_id == gestor.pk
      and c_novo.competencia == hoje.replace(day=1), r.content[:300])
    t('publicar: mensagem da web', 'rascunho' in r.json().get('mensagem', ''))
    r = cg.post(f'{M}/gestao/cursos/', {'titulo': '', 'prazo': ''}, content_type='application/json')
    t('sem título: 400 com o aviso da web', r.status_code == 400 and 'obrigatórios' in r.json().get('erro', ''), r.content[:200])
    r = cg.post(f'{M}/gestao/cursos/{c_novo.pk}/', {'tipo': 'FOCO', 'titulo': 'ZZ Curso Editado', 'prazo': (hoje + timedelta(days=9)).isoformat(),
                                                    'publicado': True}, content_type='application/json')
    c_novo.refresh_from_db()
    t('editar: publicado e renomeado', r.status_code == 200 and c_novo.publicado and c_novo.titulo == 'ZZ Curso Editado', r.content[:200])
    r = cg.post(f'{M}/gestao/cursos/{c_novo.pk}/', {'titulo': 'ZZ x', 'prazo': '2026-02-31'}, content_type='application/json')
    t('prazo inválido: 400', r.status_code == 400, r.content[:200])
    t('detalhe do curso para editar', cg.get(f'{M}/gestao/cursos/{c_novo.pk}/').json().get('titulo') == 'ZZ Curso Editado')
    c_novo.publicado = False
    c_novo.save(update_fields=['publicado'])          # não deixa curso Foco real cobrando a rede no resto do teste

    print('\n== CAPACITAÇÃO (quem precisa fazer) ==')
    js = cg.get(f'{M}/gestao/cursos/{capac.pk}/capacitacao/').json()
    marc = {p['id']: p for p in js['pessoas'] if p['id'] in (colab.pk, colab2.pk, gestor.pk)}
    t('capacitação: marcados e quem já mandou', marc[colab.pk]['marcado'] and marc[colab.pk]['com_envio'] and not marc[gestor.pk]['marcado'])
    r = cg.post(f'{M}/gestao/cursos/{capac.pk}/capacitacao/', {'colaboradores': [gestor.pk]}, content_type='application/json')
    atuais = set(capac.atribuicoes.values_list('colaborador_id', flat=True))
    t('capacitação: quem mandou fica, novo entra', r.status_code == 200 and atuais == {colab.pk, colab2.pk, gestor.pk}, atuais)
    t('capacitação em curso Foco: 404', cg.get(f'{M}/gestao/cursos/{c_novo.pk}/capacitacao/').status_code == 404)

    print('\n== CONFERIR COMPROVANTES ==')
    antes = Notification.objects.filter(user=colab).count()
    r = cg.post(f'{M}/gestao/comprovantes/{env1.pk}/revisar/', {'acao': 'recusar', 'observacao': 'Ilegível'}, content_type='application/json')
    env1.refresh_from_db()
    t('recusar: grava e avisa', r.status_code == 200 and env1.status == Comprovante.RECUSADO and env1.observacao == 'Ilegível'
      and env1.revisado_por_id == gestor.pk and Notification.objects.filter(user=colab).count() == antes + 1, r.content[:200])
    r = cg.post(f'{M}/gestao/comprovantes/{env1.pk}/revisar/', {'acao': 'xyz'}, content_type='application/json')
    t('ação inválida: 400', r.status_code == 400)
    env3 = Comprovante.objects.create(curso=capac, colaborador=colab, arquivo=arquivo(), nome_original='c3.png', tamanho=100)
    r = cg.post(f'{M}/gestao/aprovar-lote/', {'comprovantes': [env2.pk, env3.pk, env1.pk]}, content_type='application/json')
    env1.refresh_from_db(); env2.refresh_from_db(); env3.refresh_from_db()
    t('aprovar em lote: só os pendentes', r.status_code == 200 and env2.status == env3.status == Comprovante.APROVADO
      and env1.status == Comprovante.RECUSADO, r.content[:300])
    t('aprovar em lote: avisa o que não mudou', 'não mudou' in r.json().get('mensagem', ''), r.json())
    r = cg.post(f'{M}/gestao/aprovar-lote/', {'comprovantes': []}, content_type='application/json')
    t('lote vazio: 400', r.status_code == 400 and 'Marque' in r.json().get('erro', ''))

    print('\n== QUADRO + PLANILHA ==')
    js = cg.get(f'{M}/gestao/?curso={capac.pk}').json()
    t('quadro: link da planilha', bool(js.get('planilha')))
    r = Client().get(js['planilha'].split('testserver', 1)[-1])
    corpo = b''.join(r.streaming_content).decode('utf-8-sig') if r.status_code == 200 else ''
    t('planilha CSV do curso', r.status_code == 200 and 'ZZCgColab' in corpo, r.status_code)

    print('\n== COBRANÇA NO WHATSAPP (mockada) ==')
    GrupoWhatsappLoja.objects.create(setor=setor, grupo='120363000000000099', ativo=True)
    capac.atribuicoes.filter(colaborador=gestor).delete()
    Comprovante.objects.filter(curso=capac).delete()
    js = cg.get(f'{M}/gestao/cobrar/?curso={capac.pk}').json()
    loja = next((l for l in js.get('lojas', []) if l['setor']['id'] == setor.pk), None)
    t('prévia: a loja ZZ com grupo e as 2 pessoas', loja and loja['tem_grupo'] and loja['pessoas'] == 2 and 'ZZ Capacitação Gestão' in loja['texto'], js.get('lojas'))
    with mock.patch('cursos.cobranca.faltando_no_canal', return_value=['EVOLUTION_API_URL']):
        r = cg.post(f'{M}/gestao/cobrar/', {'curso': capac.pk, 'setores': [setor.pk]}, content_type='application/json')
    t('sem canal: 400 e nada gravado', r.status_code == 400 and 'não está configurado' in r.json().get('erro', '')
      and not CobrancaWhatsapp.objects.filter(setor=setor).exists(), r.content[:200])
    r = cg.post(f'{M}/gestao/cobrar/', {'curso': capac.pk, 'setores': []}, content_type='application/json')
    t('sem loja marcada: 400', r.status_code == 400 and 'Marque' in r.json().get('erro', ''))
    with mock.patch('cursos.cobranca.faltando_no_canal', return_value=[]):
        r = cg.post(f'{M}/gestao/cobrar/', {'curso': capac.pk, 'setores': [setor.pk]}, content_type='application/json')
        cob = CobrancaWhatsapp.objects.filter(setor=setor).first()
        t('cobrar: grava a cobrança da loja ZZ', r.status_code == 200 and cob is not None and cob.disparado_por_id == gestor.pk
          and cob.pessoas == 2, r.content[:300])
        r = cg.post(f'{M}/gestao/cobrar/', {'curso': capac.pk, 'setores': [setor.pk]}, content_type='application/json')
        t('cobrar de novo: não reenvia em 30 min', r.status_code == 200 and 'Não reenviado' in r.json().get('mensagem', '')
          and CobrancaWhatsapp.objects.filter(setor=setor).count() == 1, r.content[:300])
    t('envio só no commit (nunca aqui): mandar não rodou', not mandar_mock.called)
    t('histórico de cobranças', any(h['setor'] == setor.name for h in cg.get(f'{M}/gestao/cobrar/?curso={capac.pk}').json()['historico']))

    print('\n== HISTÓRICO E ANALÍTICO ==')
    js = cc.get(f'{M}/historico/').json()
    t('colaborador: só o modo "meu"', js.get('modo') == 'meu' and any(l['curso']['id'] == encerrado.pk and l['situacao'] == 'APROVADO'
                                                                       for l in js.get('linhas', [])), js.get('modo'))
    t('colaborador: pedir "todos" continua "meu"', cc.get(f'{M}/historico/?ver=todos').json().get('modo') == 'meu')
    js = cg.get(f'{M}/historico/?q=ZZ Capacitação Encerrada').json()
    item = next((i for i in js.get('itens', []) if i['curso']['id'] == encerrado.pk), None)
    t('gestor: "todos" com os números', js.get('modo') == 'todos' and item and item['resumo']['aprovados'] == 1 and item['resumo']['total'] == 1, js)
    js = cg.get(f'{M}/historico/{encerrado.pk}/').json()
    t('analítico: resumo, lojas e pessoas', js.get('resumo', {}).get('conclusao') == 100
      and js['lojas'][0]['nome'] == 'ZZ Loja Cursos Gestão' and js['linhas'][0]['pessoa']['id'] == colab.pk, js.get('resumo'))
    r = Client().get(js['planilha'].split('testserver', 1)[-1])
    t('analítico: CSV', r.status_code == 200 and 'ZZCgColab' in b''.join(r.streaming_content).decode('utf-8-sig'))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    mandar.stop()
    for p in _patches:
        p.stop()

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
