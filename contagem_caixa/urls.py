from django.urls import path

from . import views, views_notas, views_piscofins, views_piscofins_lote, views_piscofins_pdf, views_sangrias

app_name = 'contagem_caixa'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('loja/<int:loja_id>/', views.loja_detalhe, name='loja_detalhe'),
    path('loja/<int:loja_id>/salvar/', views.salvar_dia, name='salvar_dia'),
    path('loja/<int:loja_id>/conferir/', views.conferir_dia, name='conferir_dia'),
    path('loja/<int:loja_id>/saldo-inicial/', views.salvar_saldo_inicial,
         name='salvar_saldo_inicial'),
    path('importar/', views.importacao, name='importacao'),

    # Sangrias: cada registro entra sozinho no caixa do dia da loja.
    path('sangrias/', views_sangrias.sangrias, name='sangrias'),
    path('sangrias/registrar/', views_sangrias.sangria_registrar, name='sangria_registrar'),
    path('sangrias/<int:pk>/editar/', views_sangrias.sangria_editar, name='sangria_editar'),
    path('sangrias/<int:pk>/apagar/', views_sangrias.sangria_apagar, name='sangria_apagar'),
    path('sangrias/conferir/', views_sangrias.sangria_conferir, name='sangria_conferir'),
    path('sangrias/categorias/', views_sangrias.sangria_categorias, name='sangria_categorias'),
    path('sangrias/exportar/', views_sangrias.sangrias_exportar, name='sangrias_exportar'),

    # Contas a pagar · PIS/Cofins: documentos do mês e a planilha da competência.
    path('pis-cofins/', views_piscofins.piscofins_endereco_antigo, name='piscofins'),
    path('pis-cofins/cnpj/', views_piscofins.piscofins_cnpj, name='piscofins_cnpj'),
    path('pis-cofins/ler/', views_piscofins.piscofins_ler, name='piscofins_ler'),
    path('pis-cofins/lancar/', views_piscofins.piscofins_registrar, name='piscofins_registrar'),
    path('pis-cofins/lancar-varias/', views_piscofins_lote.lancar_varias, name='piscofins_lancar_varias'),
    path('pis-cofins/fora-varias/', views_piscofins_lote.fora_varias, name='piscofins_fora_varias'),
    path('pis-cofins/<int:pk>/editar/', views_piscofins.piscofins_editar, name='piscofins_editar'),
    path('pis-cofins/<int:pk>/apagar/', views_piscofins.piscofins_apagar, name='piscofins_apagar'),
    path('pis-cofins/sefaz/buscar/', views_piscofins.piscofins_sefaz_buscar, name='piscofins_sefaz_buscar'),
    path('pis-cofins/sefaz/<int:pk>/fora/', views_piscofins.piscofins_nota_fora, name='piscofins_nota_fora'),
    path('pis-cofins/nota/<int:pk>/', views_notas.nota, name='piscofins_nota'),
    path('pis-cofins/nota/<int:pk>/xml/', views_notas.nota_xml, name='piscofins_nota_xml'),
    path('pis-cofins/nota/<int:pk>/danfe/', views_notas.nota_danfe, name='piscofins_nota_danfe'),
    path('pis-cofins/nota/<int:pk>/manifestar/', views_notas.manifestar, name='piscofins_manifestar'),
    path('pis-cofins/nota/<int:pk>/baixar-xml/', views_notas.baixar_xml, name='piscofins_baixar_xml'),
    path('pis-cofins/nota/<int:pk>/entrada/', views_notas.dar_entrada, name='piscofins_entrada'),
    path('pis-cofins/sefaz/chave/', views_notas.importar_chave, name='piscofins_importar_chave'),
    path('pis-cofins/planilha/', views_piscofins.piscofins_planilha, name='piscofins_planilha'),
    path('pis-cofins/pacote/', views_piscofins.piscofins_pacote, name='piscofins_pacote'),
    path('pis-cofins/xmls/', views_piscofins.piscofins_xmls, name='piscofins_xmls'),
    # As notas em PDF: uma, as marcadas ou todas da lista.
    path('pis-cofins/pdfs/', views_piscofins_pdf.pdfs, name='piscofins_pdfs'),
    path('pis-cofins/<int:pk>/pdf/', views_piscofins_pdf.documento_pdf, name='piscofins_documento_pdf'),
    path('pis-cofins/nota/<int:pk>/pdf/', views_piscofins_pdf.nota_pdf, name='piscofins_nota_pdf'),
]
