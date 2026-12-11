"""Módulo de Advertências (08/12/2026): chamado -> advertência, status pelos anexos, lançamento no módulo,
reincidência, acessos e Conduta do /progresso/. Banco SQLite descartável; nada sai (avisos desligados).
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-advertencias-'))
(PASTA / 'zz_advertencias_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403

DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3',
                          'NAME': r'{PASTA}/banco.sqlite3'}}}}


class SemMigrations:
    def __contains__(self, item):
        return True

    def __getitem__(self, item):
        return None


MIGRATION_MODULES = SemMigrations()

USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
MEDIA_URL = '/media/'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-adv'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-adv-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_advertencias_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

# Nada de aviso de verdade (push, WhatsApp, e-mail): os avisos do chamado viram no-op.
import notifications.signals as _avisos  # noqa: E402

_avisos._notificar_eventos_do_chamado = lambda *a, **k: None
_avisos._notificar_comentario = lambda *a, **k: None
_avisos._notificar_atribuicao = lambda *a, **k: None

from datetime import date, timedelta  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.utils import timezone  # noqa: E402

from advertencias import servicos  # noqa: E402
from advertencias.models import Advertencia, GestorAdvertencias  # noqa: E402
from tickets.models import Category, Ticket, TicketAttachment, TicketComment  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
A = Advertencia
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


dp = Sector.objects.create(name='Departamento Pessoal')
loja = Sector.objects.create(name='Loja ZZ Glória')
outro_setor = Sector.objects.create(name='TI')
cat = Category.objects.create(sector=dp, name='Relações Trabalhistas - Aplicação de Medidas Disciplinares',
                              default_description='<p>Tipo de medida solicitada (Advertência Escrita ou Suspensão '
                                                  'Disciplinar):</p>')
cat_ti = Category.objects.create(sector=outro_setor, name='Suporte')
servicos.esquecer_categorias()


def pessoa(login, hierarquia, nome='ZZ', sobrenome=None, setor=loja, **kw):
    u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name=sobrenome or login, hierarchy=hierarquia, sector=setor,
                                 **kw)
    from django.test import Client
    c = Client()
    c.force_login(u)
    return u, c


superadmin, c_super = pessoa('zz.adv.super', 'SUPERADMIN')
gestor_loja, c_gloja = pessoa('zz.adv.gerente', 'PADRAO', 'Lorena', 'Gerente ZZ')
analista_dp, c_dp = pessoa('zz.adv.dp', 'ADMIN', 'Larissa', 'DP ZZ', setor=dp)
comercial, c_com = pessoa('zz.adv.com', 'PADRAO', 'Carla', 'Comercial ZZ')
gysella, _ = pessoa('zz.adv.gysella', 'PADRAO', 'Gysella', 'Moura Costa ZZ', branch_cnpj='12.345.678/0001-90')
carlos, _ = pessoa('zz.adv.carlos', 'PADRAO', 'Carlos Lucas', 'Freire Santana ZZ')


def menu_tem_advertencias(c):
    caches['local'].clear()
    return 'href="/advertencias/"' in c.get('/users/profile/', follow=True).content.decode()


print('Acesso')
t('SUPERADMIN vê o item no menu', menu_tem_advertencias(c_super))
t('quem não é gestor não vê o item', not menu_tem_advertencias(c_com))
t('quem não é gestor recebe 404', c_com.get('/advertencias/').status_code == 404
  and c_dp.get('/advertencias/nova/').status_code == 404)
r = c_super.post('/advertencias/gestores/', {'user': comercial.pk, 'observacao': 'Área comercial'})
t('SUPERADMIN coloca gestor', GestorAdvertencias.objects.filter(user=comercial).exists())
c_super.post('/advertencias/gestores/', {'user': analista_dp.pk})
t('gestor vê o menu e a lista', menu_tem_advertencias(c_com) and c_com.get('/advertencias/').status_code == 200)
t('gestor não mexe na lista de gestores', c_com.get('/advertencias/gestores/').status_code == 302)

print('Chamado antigo (texto) -> advertência')
antigo = Ticket.objects.create(
    title='FORMALIZAÇÃO DE ADVERTÊNCIA CARLOS', sector=dp, category=cat, created_by=gestor_loja,
    description='MOTIVO DA ADVERTÊNCIA: atrasos sem justificativa<br>NOME COMPLETO DO COLABORADOR : Carlos Lucas '
                'Freire<br>PDV: LOJA GLORIA')
adv_antigo = A.objects.filter(ticket=antigo).first()
t('chamado da categoria que fala em advertência vira advertência', adv_antigo is not None)
t('acha o colaborador pelo nome (parte do nome completo)', adv_antigo and adv_antigo.colaborador_id == carlos.pk,
  adv_antigo and adv_antigo.colaborador_nome)
t('motivo lido do texto', adv_antigo and adv_antigo.motivo == A.ATRASO)
t('loja vem do cadastro', adv_antigo and adv_antigo.loja == 'Loja ZZ Glória')
so_modelo = Ticket.objects.create(title='Suspensão', sector=dp, category=cat, created_by=gestor_loja,
                                  description=cat.default_description + '<p>suspensão de 3 dias</p>')
t('o texto do modelo da categoria sozinho não faz advertência', not A.objects.filter(ticket=so_modelo).exists())
fora = Ticket.objects.create(title='Advertência no sistema', sector=outro_setor, category=cat_ti,
                             created_by=gestor_loja, description='advertência no sistema')
t('chamado de outra categoria não entra', not A.objects.filter(ticket=fora).exists())

print('Status pelos anexos do chamado')


def anexo(ticket, quem, nome):
    return TicketAttachment.objects.create(ticket=ticket, uploaded_by=quem, original_filename=nome, file_size=10,
                                           file=SimpleUploadedFile(nome, b'%PDF-1.4 zz'))


anexo(antigo, gestor_loja, 'foto-ocorrencia.jpg')
adv_antigo.refresh_from_db()
t('anexo do próprio gestor antes do documento não muda nada', adv_antigo.status == A.SOLICITADA)
doc = anexo(antigo, analista_dp, 'Advertencia Carlos.pdf')
adv_antigo.refresh_from_db()
t('DP anexa o documento -> Documento enviado', adv_antigo.status == A.DOCUMENTO_ENVIADO
  and adv_antigo.documento_anexo_id == doc.pk)
assinado = anexo(antigo, gestor_loja, 'Advertencia Carlos assinada.pdf')
adv_antigo.refresh_from_db()
t('gestor anexa o assinado -> Assinada', adv_antigo.status == A.ASSINADA and adv_antigo.assinado_anexo_id == assinado.pk)

print('Novo chamado com o bloco "Dados da medida disciplinar"')
html = c_gloja.get('/tickets/create/').content.decode()
t('o formulário traz o bloco (só para a categoria disciplinar)', 'id="adv-bloco"' in html
  and f'data-categorias="{cat.pk}"' in html)
r = c_gloja.post('/tickets/create/', {
    'title': 'Advertência Gysella', 'description': '<p>Não lançou chip no Vivo GO de novo.</p>', 'sector': dp.pk,
    'category': cat.pk, 'priority': 'MEDIA', 'solution_time_hours': '24', 'adv_medida': 'ADVERTENCIA',
    'adv_colaborador': gysella.pk, 'adv_motivo': 'NORMA', 'adv_data_prevista': '2026-12-10',
    'adv_data_ocorrencia': '2026-12-03', 'adv_verbal_anterior': '1', 'adv_verbal_data': '2026-11-02',
    'adv_verbal_obs': 'mesmo problema'})
novo = Ticket.objects.filter(title='Advertência Gysella').first()
adv = A.objects.filter(ticket=novo).first() if novo else None
t('chamado aberto e advertência criada', r.status_code == 302 and adv is not None)
t('campos do formulário gravados', adv and adv.colaborador_id == gysella.pk and adv.motivo == A.NORMA
  and adv.data_prevista == date(2026, 12, 10) and adv.verbal_anterior and adv.verbal_data == date(2026, 11, 2))
t('nome, loja e filial do cadastro', adv and adv.loja == 'Loja ZZ Glória' and adv.filial == '12.345.678/0001-90')
novo.refresh_from_db()
t('resumo no começo da mensagem do chamado', novo.description.startswith('<p><b>Solicitação de advertência')
  and 'Violação de norma interna' in novo.description and 'Não lançou chip' in novo.description)
t('Loja/Local do chamado preenchido pelo cadastro', novo.store_location == 'Loja ZZ Glória')
t('uma advertência só por chamado', A.objects.filter(ticket=novo).count() == 1)
html = c_gloja.get(f'/tickets/{novo.pk}/').content.decode()
t('o chamado mostra o andamento (sem link do módulo para quem não é gestor)',
  'Advertência — ' in html and 'Abrir no módulo' not in html)
t('para o gestor do módulo o chamado tem o link', 'Abrir no módulo' in c_dp.get(f'/tickets/{novo.pk}/').content.decode())

r = c_gloja.post('/tickets/create/', {
    'title': 'Suspensão Fulano', 'description': '<p>Advertência já aplicada antes; agora suspensão.</p>',
    'sector': dp.pk, 'category': cat.pk, 'priority': 'MEDIA', 'solution_time_hours': '24', 'adv_medida': 'SUSPENSAO'})
susp = Ticket.objects.filter(title='Suspensão Fulano').first()
t('suspensão não vira advertência (nem depois, na sincronização)', susp and not A.objects.filter(ticket=susp).exists()
  and servicos.sincronizar() == 0 and not A.objects.filter(ticket=susp).exists())
r = c_gloja.post('/tickets/create/', {
    'title': 'Impressora', 'description': '<p>quebrou</p>', 'sector': outro_setor.pk, 'category': cat_ti.pk,
    'priority': 'MEDIA', 'solution_time_hours': '24', 'adv_medida': 'ADVERTENCIA', 'adv_colaborador': gysella.pk,
    'adv_motivo': 'FALTA'})
imp = Ticket.objects.filter(title='Impressora').first()
t('campos de advertência em outra categoria são ignorados', imp and not A.objects.filter(ticket=imp).exists())

print('Reincidência')
servicos.marcar_reincidencia([adv])
t('primeira da Gysella não é reincidente', not adv.reincidente and adv.numero == 1)
r = c_com.post('/advertencias/nova/', {
    'adv_colaborador': gysella.pk, 'adv_motivo': 'NORMA', 'adv_data_prevista': '2026-12-20',
    'adv_relato': 'De novo sem lançar chip', 'status': 'SOLICITADA', 'abrir_chamado': '1'})
seg = A.objects.filter(colaborador=gysella, origem='MODULO').first()
t('gestor lança direto no módulo, com chamado para o DP', r.status_code == 302 and seg and seg.ticket_id
  and seg.ticket.category_id == cat.pk and seg.ticket.created_by_id == comercial.pk)
t('o chamado aberto pelo módulo não cria outra advertência', A.objects.filter(ticket=seg.ticket).count() == 1)
servicos.marcar_reincidencia([seg])
t('segunda da Gysella: reincidente, 2ª, mesmo motivo', seg.reincidente and seg.numero == 2 and seg.mesmo_motivo)
seg_html = c_com.get(f'/advertencias/{seg.pk}/').content.decode()
t('detalhe mostra reincidência e histórico', 'Reincidente · 2ª' in seg_html and 'Histórico' in seg_html)
lista_html = c_com.get('/advertencias/?reincidente=1').content.decode()
t('filtro só reincidentes', f'/advertencias/{seg.pk}/' in lista_html and f'/advertencias/{adv.pk}/' not in lista_html)

print('Anexos pelo módulo')
r = c_dp.post(f'/advertencias/{seg.pk}/anexar/', {'tipo': 'documento',
                                                  'arquivo': SimpleUploadedFile('termo.pdf', b'%PDF zz')})
seg.refresh_from_db()
t('DP anexa o documento pelo módulo: vira anexo do chamado e status anda', seg.status == A.DOCUMENTO_ENVIADO
  and seg.documento_anexo and seg.documento_anexo.ticket_id == seg.ticket_id)
t('o chamado ganha um comentário avisando', TicketComment.objects.filter(ticket=seg.ticket,
                                                                       comment__icontains='para assinatura').exists())
c_com.post(f'/advertencias/{seg.pk}/anexar/', {'tipo': 'assinado',
                                               'arquivo': SimpleUploadedFile('assinado.pdf', b'%PDF zz')})
seg.refresh_from_db()
t('assinado pelo módulo -> Assinada', seg.status == A.ASSINADA and seg.assinado_anexo_id)
r = c_com.post(f'/advertencias/{seg.pk}/anexar/', {'tipo': 'assinado',
                                                   'arquivo': SimpleUploadedFile('virus.exe', b'MZ')})
t('arquivo de tipo estranho é recusado', TicketAttachment.objects.filter(original_filename='virus.exe').count() == 0)

r = c_super.post('/advertencias/nova/', {
    'adv_colaborador': carlos.pk, 'adv_motivo': 'OUTRO', 'adv_motivo_outro': 'Uso do celular no atendimento',
    'status': 'ASSINADA', 'assinado': SimpleUploadedFile('antiga.pdf', b'%PDF zz')})
hist = A.objects.filter(colaborador=carlos, origem='MODULO').first()
t('registro sem chamado (da planilha), com o PDF guardado no módulo', hist and not hist.ticket_id
  and hist.status == A.ASSINADA and hist.assinado_arquivo and hist.motivo_texto == 'Uso do celular no atendimento')
r = c_super.post('/advertencias/nova/', {'adv_colaborador': carlos.pk, 'adv_motivo': 'OUTRO'})
t('"Outro" sem descrição é recusado', A.objects.filter(colaborador=carlos).count() == 2)

print('Edição')
from advertencias.models import EventoAdvertencia as Ev  # noqa: E402
status_antes = adv.status
r = c_dp.post(f'/advertencias/{adv.pk}/editar/', {
    'adv_colaborador': gysella.pk, 'adv_motivo': 'NORMA', 'adv_data_prevista': '2026-12-11', 'status': 'CANCELADA',
    'observacao': 'Negada pela diretoria'})
adv.refresh_from_db()
t('editar não cancela (cancelar tem botão próprio, com motivo)', adv.status == status_antes
  and adv.observacao == 'Negada pela diretoria')
ev = adv.eventos.filter(acao=Ev.EDITADA).first()
campos = {x['campo']: x for x in (ev.alteracoes if ev else [])}
t('a edição fica no histórico com o antes e o depois', ev and ev.autor_id == analista_dp.pk
  and 'Motivo' not in campos and campos.get('Status') is None
  and campos.get('Observação do DP', {}).get('depois') == 'Negada pela diretoria'
  and campos.get('Data prevista de aplicação', {}).get('depois') == '11/12/2026', ev and ev.alteracoes)
t('quem registrou também está no histórico', adv.eventos.filter(acao=Ev.CRIADA).exists())

print('Cancelar (09/12/2026)')
r = c_dp.post(f'/advertencias/{adv.pk}/cancelar/', {'motivo': 'x'})
adv.refresh_from_db()
t('cancelar sem motivo é recusado', adv.status != A.CANCELADA)
r = c_gloja.post(f'/advertencias/{adv.pk}/cancelar/', {'motivo': 'Negada pela diretoria'})
adv.refresh_from_db()
t('quem não é gestor do módulo não cancela (404)', r.status_code == 404 and adv.status != A.CANCELADA)
r = c_dp.post(f'/advertencias/{adv.pk}/cancelar/', {'motivo': 'Negada pela diretoria'})
adv.refresh_from_db()
t('gestor cancela: continua existindo, como cancelada', adv.status == A.CANCELADA
  and adv.cancelada_por_id == analista_dp.pk and adv.cancelada_em and adv.motivo_cancelamento == 'Negada pela diretoria'
  and A.objects.filter(pk=adv.pk).exists())
t('o cancelamento fica no histórico com o motivo', adv.eventos.filter(acao=Ev.CANCELADA, autor=analista_dp,
                                                                      texto='Negada pela diretoria').exists())
html = c_dp.get(f'/advertencias/{adv.pk}/').content.decode()
t('a página mostra "Advertência cancelada", o motivo e o histórico', 'Advertência cancelada' in html
  and 'Negada pela diretoria' in html and 'Histórico desta advertência' in html and 'Reativar' in html)
t('a lista continua mostrando, como cancelada', 'Cancelada' in c_dp.get('/advertencias/?status=CANCELADA').content.decode())
anexo(novo, analista_dp, 'outro.pdf')
adv.refresh_from_db()
t('anexo novo no chamado não ressuscita a cancelada', adv.status == A.CANCELADA)
r = c_dp.post(f'/advertencias/{adv.pk}/anexar/', {'tipo': 'documento',
                                                   'arquivo': SimpleUploadedFile('x.pdf', b'%PDF zz')}, follow=True)
adv.refresh_from_db()
t('pelo módulo não anexa em cancelada', adv.status == A.CANCELADA and 'reative antes' in r.content.decode())
servicos.marcar_reincidencia([seg])
t('a cancelada não conta na reincidência', not seg.reincidente)
r = c_super.post(f'/advertencias/{adv.pk}/reativar/', {})
adv.refresh_from_db()
t('SUPERADMIN reativa (status volta pelo que ela tem) e fica no histórico', adv.status != A.CANCELADA
  and not adv.cancelada_por_id and adv.eventos.filter(acao=Ev.REATIVADA, autor=superadmin).exists())
c_super.post(f'/advertencias/{adv.pk}/cancelar/', {'motivo': 'Negada pela diretoria, de novo'})
adv.refresh_from_db()
t('SUPERADMIN também cancela', adv.status == A.CANCELADA and adv.cancelada_por_id == superadmin.pk)
t('histórico de tudo: registro, edição, cancelamentos e reativação',
  {'CRIADA', 'EDITADA', 'CANCELADA', 'REATIVADA'} <= set(adv.eventos.values_list('acao', flat=True)))
t('o anexo assinado pelo módulo ficou no histórico', seg.eventos.filter(acao=Ev.ANEXO).exists())

print('Exportar')
r = c_com.get('/advertencias/?exportar=xlsx')
t('exporta Excel', r.status_code == 200 and r['Content-Type'].startswith('application/vnd.openxml'))

print('Conduta do /progresso/')
from carreira.regras import _conduta  # noqa: E402
hoje = timezone.localdate()
A.objects.filter(pk=seg.pk).update(data_prevista=hoje - timedelta(days=5))
t('advertência assinada do módulo derruba a Conduta', _conduta(gysella, None, hoje)['situacao'] != 'ok',
  _conduta(gysella, None, hoje))
A.objects.filter(pk=seg.pk).update(data_prevista=hoje - timedelta(days=200))
t('antiga (fora dos 3 meses) não conta', _conduta(gysella, None, hoje)['situacao'] == 'ok',
  _conduta(gysella, None, hoje))

print('Excluir de vez (11/12/2026)')
from advertencias.models import AdvertenciaExcluida  # noqa: E402
from advertencias.models import EventoAdvertencia  # noqa: E402

A.objects.filter(pk=seg.pk).update(data_prevista=hoje - timedelta(days=5))
t('antes: a assinada derruba a Conduta', _conduta(gysella, None, hoje)['situacao'] != 'ok')
seg.refresh_from_db()
html_super = c_super.get(f'/advertencias/{seg.pk}/').content.decode()
t('SUPERADMIN vê o "Excluir de vez"', 'data-excluir-advertencia' in html_super)
t('gestor não vê o botão', 'data-excluir-advertencia' not in c_com.get(f'/advertencias/{seg.pk}/').content.decode())
t('gestor não exclui (404)', c_com.post(f'/advertencias/{seg.pk}/excluir/', {'motivo': 'Lançada errado'}).status_code == 404
  and A.objects.filter(pk=seg.pk).exists())
c_super.post(f'/advertencias/{seg.pk}/excluir/', {'motivo': ' '})
t('sem motivo não exclui', A.objects.filter(pk=seg.pk).exists())
n_eventos = seg.eventos.count()
r = c_super.post(f'/advertencias/{seg.pk}/excluir/', {'motivo': 'Lançada no colaborador errado'})
t('SUPERADMIN exclui e volta para a lista', r.status_code == 302 and r['Location'].endswith('/advertencias/')
  and not A.objects.filter(pk=seg.pk).exists())
t('o histórico vai junto', n_eventos and not EventoAdvertencia.objects.filter(advertencia_id=seg.pk).exists())
ex = AdvertenciaExcluida.objects.filter(advertencia_id=seg.pk).first()
t('fica o registro: quem, por quê e a cópia com o histórico', ex and ex.excluida_por_id == superadmin.pk
  and ex.motivo == 'Lançada no colaborador errado' and len(ex.dados.get('historico', [])) == n_eventos
  and ex.colaborador_nome.startswith('Gysella'), ex and ex.dados)
t('a página dela some (404)', c_super.get(f'/advertencias/{seg.pk}/').status_code == 404)
t('deixa de contar na Conduta', _conduta(gysella, None, hoje)['situacao'] == 'ok', _conduta(gysella, None, hoje))

adv_antigo.refresh_from_db()
c_super.post(f'/advertencias/{adv_antigo.pk}/excluir/', {'motivo': 'Duplicada do chamado'})
t('a que veio do chamado também sai, e o chamado fica', not A.objects.filter(ticket=antigo).exists()
  and Ticket.objects.filter(pk=antigo.pk).exists()
  and AdvertenciaExcluida.objects.filter(ticket_id=antigo.pk).exists())
t('o anexo do chamado fica', TicketAttachment.objects.filter(pk=assinado.pk).exists())
servicos.sincronizar()
antigo.refresh_from_db()
antigo.save()
t('nem a sincronização nem salvar o chamado trazem de volta', not A.objects.filter(ticket=antigo).exists())
t('a lista abre sem ela', c_super.get('/advertencias/').status_code == 200)

hist.refresh_from_db()
arquivo, armazenamento = hist.assinado_arquivo.name, hist.assinado_arquivo.storage
t('a da planilha tem o PDF guardado no módulo', bool(arquivo) and armazenamento.exists(arquivo))
c_super.post(f'/advertencias/{hist.pk}/excluir/', {'motivo': 'PDF de outra pessoa'})
t('excluída, o PDF próprio sai do armazenamento', not A.objects.filter(pk=hist.pk).exists()
  and not armazenamento.exists(arquivo))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
