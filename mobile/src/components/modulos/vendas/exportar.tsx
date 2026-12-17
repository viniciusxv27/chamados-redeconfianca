/** Exportar as vendas do filtro da lista (o /vendas/exportar/ da web): planilha ou CSV, por produto ou por serviço. */
import { useState } from 'react';

import { Alert } from 'react-native';

import { AvisoErro, Folha } from '@/components/chamados/folha';
import { abrirArquivo } from '@/components/modulos/comum';
import { Botao, Segmentado, Texto } from '@/components/ui';
import { mensagemDoErro } from '@/services/api';
import { type Filtros, gestao, resultado } from '@/services/modulos/vendas_gestao';

/** "Exportar PDF" do Resultado, do Painel Diário e das Parciais (15/12/2026): a página como está, com os filtros. */
export function BotaoPdf({ tela, pagina = '', filtros }: { tela: 'resultado' | 'painel' | 'parciais'; pagina?: string; filtros: Filtros }) {
  const [gerando, setGerando] = useState(false);
  async function gerar() {
    setGerando(true);
    try {
      const r = await resultado.pdf(tela, pagina, filtros);
      await abrirArquivo(r.url, r.nome);
    } catch (e) {
      Alert.alert('Não saiu o PDF', mensagemDoErro(e));
    } finally {
      setGerando(false);
    }
  }
  return <Botao titulo={gerando ? 'Gerando o PDF…' : 'Exportar PDF'} icone="document-outline" variante="secundario" tamanho="sm" carregando={gerando} onPress={() => void gerar()} />;
}

export function ExportarVendas({ aberta, filtros, resumo, aoFechar }: { aberta: boolean; filtros: Filtros; resumo: string; aoFechar: () => void }) {
  const [tipo, setTipo] = useState<'produto' | 'servico'>('produto');
  const [formato, setFormato] = useState<'xlsx' | 'csv'>('xlsx');
  const [gerando, setGerando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function gerar() {
    setErro(null);
    setGerando(true);
    try {
      const r = await gestao.exportar(filtros, formato, tipo);
      if (!r.vendas) return setErro('Nenhuma venda neste filtro.');
      aoFechar();
      await abrirArquivo(r.url, r.nome);
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setGerando(false);
    }
  }

  return (
    <Folha aberta={aberta} aoFechar={aoFechar} titulo="Exportar vendas" subtitulo={resumo} acao={{ titulo: 'Gerar arquivo', icone: 'download-outline', carregando: gerando, onPress: () => void gerar() }}>
      <Segmentado
        opcoes={[
          { valor: 'produto', rotulo: 'Produtos' },
          { valor: 'servico', rotulo: 'Serviços' },
        ]}
        valor={tipo}
        aoMudar={setTipo}
      />
      <Segmentado
        opcoes={[
          { valor: 'xlsx', rotulo: 'Excel' },
          { valor: 'csv', rotulo: 'CSV' },
        ]}
        valor={formato}
        aoMudar={setFormato}
      />
      <Texto variante="legenda" tom="fraco">
        O arquivo sai com os filtros que estão na lista. Depois de abrir, dá para salvar ou compartilhar.
      </Texto>
      <AvisoErro mensagem={erro} />
    </Folha>
  );
}
