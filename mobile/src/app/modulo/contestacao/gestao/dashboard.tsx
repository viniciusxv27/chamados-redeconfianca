import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Indicador, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { COR_CONTESTACAO, compartilharCsv, Secao } from '@/components/modulos/contestacao/pecas';
import { Botao, Cartao, Chip, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useDashboard } from '@/hooks/modulos/contestacao';
import { mensagemDoErro } from '@/services/api';
import { contestacaoGestao, type LinhaPainel } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';

function mesDe(delta: number, base?: string) {
  const agora = new Date();
  const [a, m] = base ? base.split('-').map(Number) : [agora.getFullYear(), agora.getMonth() + 1];
  const d = new Date(a, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/**
 * Dashboard da contestação (/contestacao/dashboard/): as mesmas contas da web para o mês escolhido
 * (ou todos), e as 3 exportações em CSV com o mesmo recorte — o arquivo vai pelo compartilhar.
 */
export default function DashboardContestacao() {
  const [mes, setMes] = useState(mesDe(0));
  const consulta = useDashboard(mes);
  const d = consulta.data;
  const [exportando, setExportando] = useState('');

  async function exportar(tipo: string) {
    setExportando(tipo);
    try {
      const { conteudo, nome } = await contestacaoGestao.exportar(tipo, mes);
      await compartilharCsv(conteudo, nome);
    } catch (erro) {
      Alert.alert('Não deu para exportar', mensagemDoErro(erro));
    } finally {
      setExportando('');
    }
  }

  return (
    <TelaModulo
      titulo="Dashboard"
      subtitulo="Contestação"
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      esqueleto="painel">
      <View className="flex-row flex-wrap items-center gap-2">
        <Botao titulo="‹" variante="secundario" tamanho="sm" larguraTotal={false} desativado={!mes} onPress={() => setMes((m) => mesDe(-1, m))} />
        <Texto variante="corpoForte">{mes ? (d?.mes_rotulo || mes) : 'Todos os meses'}</Texto>
        <Botao titulo="›" variante="secundario" tamanho="sm" larguraTotal={false} desativado={!mes} onPress={() => setMes((m) => mesDe(1, m))} />
        <Chip rotulo="Todos" ativo={!mes} onPress={() => setMes(mes ? '' : mesDe(0))} />
      </View>
      {d ? (
        <>
          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Total na base" valor={String(d.total_na_base)} detalhe={reais(d.receita_na_base)} icone="server-outline" cor={estado.secundaria} />
            <Indicador rotulo="Total enviado" valor={String(d.total_enviado)} detalhe={reais(d.receita_contestada)} icone="paper-plane-outline" cor={COR_CONTESTACAO} />
            <Indicador rotulo="Aceitas" valor={String(d.total_aceito)} detalhe={reais(d.receita_aceita)} icone="checkmark-circle-outline" cor={estado.sucesso} />
            <Indicador rotulo="Recusadas" valor={String(d.total_recusado)} icone="close-circle-outline" cor={estado.perigo} />
            <Indicador rotulo="Pendentes" valor={String(d.total_pendente)} icone="hourglass-outline" cor={estado.alerta} />
            <Indicador rotulo="Taxa de aprovação" valor={`${d.taxa_aprovacao.toLocaleString('pt-BR')}%`} icone="trending-up-outline" cor={estado.info} />
          </View>
          <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
            <LinhaValor rotulo="Tempo médio até a análise" valor={d.tempo_analise} />
            <LinhaValor rotulo="Tempo médio aguardando o gerente" valor={d.tempo_gerente} />
            <LinhaValor rotulo="Tempo médio até o pagamento" valor={d.tempo_pagamento} />
          </Cartao>

          <Secao titulo="EXPORTAR (CSV)">
            <Texto variante="legenda" tom="suave">
              {d.mes_rotulo ? `Os arquivos saem só com ${d.mes_rotulo}.` : 'Os arquivos saem com todos os meses.'}
            </Texto>
            {d.exportacoes.map((e) => (
              <Botao key={e.tipo} titulo={e.rotulo} icone="share-outline" variante="secundario" carregando={exportando === e.tipo} desativado={!!exportando && exportando !== e.tipo} onPress={() => void exportar(e.tipo)} />
            ))}
          </Secao>

          <Tabela titulo="POR PILAR" linhas={d.por_pilar} />
          <Tabela titulo="POR LOJA" linhas={d.por_filial} />
          <Secao titulo="POR SITUAÇÃO">
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
              {d.por_status.map((s) => (
                <LinhaValor key={s.status} rotulo={s.rotulo} valor={String(s.total)} />
              ))}
            </Cartao>
          </Secao>
        </>
      ) : null}
    </TelaModulo>
  );
}

function Tabela({ titulo, linhas }: { titulo: string; linhas: LinhaPainel[] }) {
  if (!linhas.length) return null;
  return (
    <Secao titulo={titulo}>
      {linhas.map((l) => (
        <Cartao key={l.nome} style={{ padding: 12, gap: 4 }}>
          <Texto variante="corpoForte" numberOfLines={1}>
            {l.nome}
          </Texto>
          <Texto variante="legenda" tom="suave">
            {l.total} enviadas · {l.aceitos} aceitas · {l.recusados} recusadas · {l.poderiam_ser_contestadas} poderiam ser contestadas
          </Texto>
        </Cartao>
      ))}
    </Secao>
  );
}
