import * as DocumentPicker from 'expo-document-picker';
import { type Href, router } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { Alert, FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { AZUL_FINANCEIRO, avisarResultado, Aviso, Folha, mesDe, rotuloMes, SeloSituacao } from '@/components/modulos/financeiro/pecas';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Campo, Cartao, Chip, EsqueletoLista, EstadoErro, EstadoVazio, Selo, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { useAcaoFinanceiro, useNotas } from '@/hooks/modulos/financeiro';
import { mensagemDoErro } from '@/services/api';
import { financeiro, type NotaResumo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const TIPOS = [
  { valor: '', rotulo: 'Todas' },
  { valor: 'saida', rotulo: 'Saída' },
  { valor: 'entrada', rotulo: 'Entrada' },
  { valor: 'devolucao', rotulo: 'Devolução' },
];

/** Notas fiscais (/financeiro/notas/): lista, importar XML, puxar da SEFAZ (PIS/Cofins) e abrir a nota. */
export default function ListaNotas() {
  const [status, setStatus] = useState('');
  const [tipo, setTipo] = useState('');
  const [origem, setOrigem] = useState('');
  const [texto, setTexto] = useState('');
  const [busca, setBusca] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 400);
    return () => clearTimeout(t);
  }, [texto]);
  const filtro = useMemo(() => ({ status: status || undefined, tipo: tipo || undefined, origem: origem || undefined, q: busca || undefined }), [status, tipo, origem, busca]);
  const consulta = useNotas(filtro);
  const primeira = consulta.data?.pages[0];
  const notas = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const [folhaSefaz, setFolhaSefaz] = useState(false);
  const importar = useAcaoFinanceiro(financeiro.importarXml);

  async function importarXml() {
    const r = await DocumentPicker.getDocumentAsync({ multiple: true, copyToCacheDirectory: true, type: ['text/xml', 'application/xml', 'application/zip', 'application/x-zip-compressed', '*/*'] });
    if (r.canceled || !r.assets.length) return;
    try {
      const res = await importar.mutateAsync(r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'text/xml' })));
      const c = res.conta;
      const linhas = [
        c.importada + c.completada ? `${c.importada + c.completada} nota(s) importada(s) para a lista.` : '',
        c.cancelada ? `${c.cancelada} cancelamento(s) aplicado(s).` : '',
        c.repetida ? `${c.repetida} já estavam na lista.` : '',
        ...res.resultados.filter((x) => x.situacao === 'erro').slice(0, 5).map((x) => `${x.arquivo}: ${x.erro}`),
      ].filter(Boolean);
      Alert.alert('Importação do XML', linhas.join('\n') || 'Nada importado.');
      const so = res.resultados.filter((x) => x.situacao !== 'erro' && x.id);
      if (res.resultados.length === 1 && so[0]?.id) router.push(`/modulo/financeiro/nota/${so[0].id}` as Href);
    } catch (e) {
      Alert.alert('Não deu certo', mensagemDoErro(e));
    }
  }

  const cabecalho = (
    <View style={{ gap: 14, paddingBottom: 4 }}>
      {primeira?.config ? (
        <Aviso
          texto={`Emissão ${primeira.config.ligado ? 'ligada' : 'desligada'} · ${primeira.config.ambiente_nome}${primeira.config.producao ? ' (nota de verdade)' : ' (teste, sem valor fiscal)'}`}
          cor={primeira.config.ligado ? (primeira.config.producao ? '#E74C3C' : '#F39C12') : '#6B7280'}
          icone="shield-checkmark-outline"
        />
      ) : null}
      {primeira?.pode_emitir ? (
        <View className="flex-row flex-wrap gap-2">
          <Botao titulo="Importar XML" icone="cloud-upload-outline" variante="secundario" tamanho="sm" larguraTotal={false} carregando={importar.isPending} onPress={() => void importarXml()} />
          <Botao titulo={`Puxar da SEFAZ${primeira.sefaz_pendentes ? ` (${primeira.sefaz_pendentes})` : ''}`} icone="download-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setFolhaSefaz(true)} />
          {primeira.tem_emitente ? (
            <Botao titulo="Nova NF-e (portal)" icone="add" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirNoPortal('/financeiro/notas/nova/', 'Nova NF-e')} />
          ) : null}
        </View>
      ) : null}
      <Campo icone="search" placeholder="Destinatário, CNPJ, chave, número…" value={texto} onChangeText={setTexto} autoCorrect={false} />
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
        <Chip rotulo={`Todas${primeira?.total_geral != null ? ` (${primeira.total_geral})` : ''}`} ativo={status === ''} onPress={() => setStatus('')} />
        {(primeira?.contagem ?? []).map((c) => (
          <Chip key={c.valor} rotulo={`${c.rotulo} (${c.n})`} ativo={status === c.valor} onPress={() => setStatus(c.valor)} />
        ))}
      </ScrollView>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
        {TIPOS.map((t) => (
          <Chip key={t.valor} rotulo={t.rotulo} ativo={tipo === t.valor} onPress={() => setTipo(t.valor)} />
        ))}
        {(primeira?.origens ?? []).map((o) => (
          <Chip key={o.valor} rotulo={o.rotulo} ativo={origem === o.valor} onPress={() => setOrigem(origem === o.valor ? '' : o.valor)} />
        ))}
      </ScrollView>
    </View>
  );

  return (
    <Tela>
      <BarraDetalhe
        direita={
          primeira?.e_superadmin ? (
            <BotaoIcone icone="settings-outline" rotulo="Configuração da NF-e (portal)" onPress={() => void abrirNoPortal('/financeiro/notas/configuracao/', 'Configuração da NF-e')} />
          ) : undefined
        }
      />
      {consulta.isPending ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Notas fiscais" subtitulo="NF-e de saída, entrada e devolução" />
          <View className="px-5">
            <EsqueletoLista quantos={5} />
          </View>
        </ScrollView>
      ) : consulta.isError && !notas.length ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Notas fiscais" />
          <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
        </ScrollView>
      ) : (
        <FlatList
          data={notas}
          keyExtractor={(n) => String(n.id)}
          renderItem={({ item }) => <CartaoNota n={item} />}
          ListHeaderComponent={
            <View style={{ marginHorizontal: -20 }}>
              <CabecalhoGrande titulo="Notas fiscais" subtitulo="NF-e de saída, entrada e devolução" />
              <View style={{ paddingHorizontal: 20 }}>{cabecalho}</View>
            </View>
          }
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={<EstadoVazio icone="document-text-outline" titulo="Nenhuma nota" texto="Mude os filtros ou importe o XML." />}
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 12 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={
            <RefreshControl refreshing={consulta.isRefetching && !consulta.isFetchingNextPage} onRefresh={() => void consulta.refetch()} tintColor={AZUL_FINANCEIRO} colors={[AZUL_FINANCEIRO]} />
          }
          keyboardDismissMode="on-drag"
          keyboardShouldPersistTaps="handled"
        />
      )}
      <FolhaSefaz aberta={folhaSefaz} competencia={primeira?.sefaz_competencia} aoFechar={() => setFolhaSefaz(false)} />
    </Tela>
  );
}

function CartaoNota({ n }: { n: NotaResumo }) {
  return (
    <Cartao onPress={() => router.push(`/modulo/financeiro/nota/${n.id}` as Href)} style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-start justify-between gap-3">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={1}>
            {n.numero ? `NF-e nº ${n.numero}` : `Rascunho #${n.id}`}
            {n.serie ? ` · série ${n.serie}` : ''}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {n.dest_nome}
          </Texto>
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {[n.rotulo_tipo, n.natureza, dataHora(n.emitida_em ?? n.criado_em)].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <Texto variante="corpoForte">{reais(n.valor_total)}</Texto>
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <SeloSituacao status={n.status} nome={n.status_nome} />
        {n.ambiente === '2' && n.origem === 'PORTAL' ? <Selo texto="homologação" cor="#F39C12" ponto={false} /> : null}
        {n.origem !== 'PORTAL' ? <Selo texto={n.origem === 'TERCEIRO' ? 'recebida' : 'importada'} cor="#3B82F6" ponto={false} /> : null}
        {n.lancada ? <Selo texto="lançada" cor="#27AE60" ponto={false} /> : null}
        {n.so_resumo ? <Selo texto="só resumo" cor="#9CA3AF" ponto={false} /> : null}
      </View>
    </Cartao>
  );
}

function FolhaSefaz({ aberta, competencia, aoFechar }: { aberta: boolean; competencia?: string; aoFechar: () => void }) {
  return (
    <Folha aberta={aberta} titulo="Puxar da SEFAZ" aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        Traz para a lista as NF-e recebidas na SEFAZ no mês (as mesmas da visão SEFAZ do PIS/Cofins). Sem o XML completo, entra só o resumo.
      </Texto>
      {aberta && competencia ? <CorpoSefaz competencia={competencia} aoFechar={aoFechar} /> : null}
    </Folha>
  );
}

function CorpoSefaz({ competencia, aoFechar }: { competencia: string; aoFechar: () => void }) {
  const [mes, setMes] = useState(competencia);
  const acao = useAcaoFinanceiro(financeiro.importarSefaz);
  return (
    <>
      {mes ? (
        <View className="flex-row items-center justify-between">
          <BotaoIcone icone="chevron-back" rotulo="Mês anterior" onPress={() => setMes(mesDe(`${mes}-01`, -1))} />
          <Texto variante="titulo3">{rotuloMes(mes)}</Texto>
          <BotaoIcone icone="chevron-forward" rotulo="Próximo mês" onPress={() => setMes(mesDe(`${mes}-01`, 1))} />
        </View>
      ) : null}
      <Botao titulo="Puxar as notas do mês" icone="download-outline" desativado={!mes} carregando={acao.isPending} onPress={() => void avisarResultado(acao.mutateAsync(mes), aoFechar)} />
    </>
  );
}
