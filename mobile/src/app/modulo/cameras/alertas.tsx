import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { CartaoAlerta, confirmar } from '@/components/modulos/cameras/pecas';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Cartao, Chip, Entrada, EsqueletoLista, EstadoErro, EstadoVazio, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { useAlertasCameras, useLoteAlertas } from '@/hooks/modulos/cameras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { AcaoLote, Opcao, PedidoLote } from '@/services/modulos/cameras';

const STATUS_PADRAO: Opcao[] = [
  { valor: 'abertos', rotulo: 'Abertos' },
  { valor: 'NOVO', rotulo: 'Novo' },
  { valor: 'ANALISE', rotulo: 'Em análise' },
  { valor: 'CONFIRMADO', rotulo: 'Furto confirmado' },
  { valor: 'FALSO', rotulo: 'Falso alarme' },
];

/**
 * Os alertas da web (/cameras/alertas/), com os mesmos filtros: situação, tipo e loja. Abertos vêm do mais provável.
 * "Selecionar" trata vários de uma vez (cameras/views.py alertas_lote): em análise, falso alarme (com motivo) ou apagar,
 * nos marcados ou em todos os do filtro.
 */
export default function AlertasCameras() {
  const cores = useCores();
  const [status, setStatus] = useState('abertos');
  const [tipo, setTipo] = useState('');
  const [loja, setLoja] = useState(0);
  const [selecionando, setSelecionando] = useState(false);
  const [marcados, setMarcados] = useState<Set<number>>(new Set());
  const [todosDoFiltro, setTodosDoFiltro] = useState(false);
  const [motivo, setMotivo] = useState('');
  const [pedindoMotivo, setPedindoMotivo] = useState(false);
  const lote = useLoteAlertas();
  const filtro = useMemo(() => ({ status, tipo: tipo || undefined, loja: loja ? String(loja) : undefined }), [status, tipo, loja]);
  const consulta = useAlertasCameras(filtro);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.alertas) ?? [], [consulta.data]);
  const primeira = consulta.data?.pages[0];
  const lojas = useMemo(
    () => [{ id: 0, nome: 'Todas as lojas' }, ...(primeira?.opcoes.lojas ?? []).map((o) => ({ id: Number(o.valor), nome: o.rotulo }))],
    [primeira],
  );
  const total = primeira?.total ?? 0;
  const quantos = todosDoFiltro ? total : marcados.size;

  function trocarFiltro(fn: () => void) {
    fn();
    setMarcados(new Set());
    setTodosDoFiltro(false);
  }

  function marcar(id: number) {
    setTodosDoFiltro(false);
    setMarcados((atual) => {
      const novo = new Set(atual);
      if (novo.has(id)) novo.delete(id);
      else novo.add(id);
      return novo;
    });
  }

  function sairDaSelecao() {
    setSelecionando(false);
    setMarcados(new Set());
    setTodosDoFiltro(false);
    setPedindoMotivo(false);
    setMotivo('');
  }

  async function aplicar(acao: AcaoLote) {
    if (!quantos) return;
    if (acao === 'FALSO' && !motivo) {
      setPedindoMotivo(true);
      return;
    }
    const nome = acao === 'apagar' ? 'Apagar' : acao === 'FALSO' ? 'Marcar como falso alarme' : 'Marcar como em análise';
    const texto =
      acao === 'apagar'
        ? `${quantos} alerta(s) ${todosDoFiltro ? 'do filtro ' : ''}vão ser apagados com fotos e vídeos. Não dá para desfazer.`
        : `${quantos} alerta(s) ${todosDoFiltro ? 'do filtro ' : ''}vão mudar de situação.${acao === 'FALSO' ? ' A análise passa a levar o motivo em conta.' : ''}`;
    if (!(await confirmar(`${nome}?`, texto, nome, acao === 'apagar'))) return;
    const pedido: PedidoLote = todosDoFiltro
      ? { acao, todos_do_filtro: '1', filtros: { status, tipo: tipo || undefined, loja: loja ? String(loja) : undefined }, motivo_falso: acao === 'FALSO' ? motivo : undefined }
      : { acao, ids: [...marcados], motivo_falso: acao === 'FALSO' ? motivo : undefined };
    lote.mutate(pedido, { onSuccess: () => sairDaSelecao() });
  }

  return (
    <Tela>
      <BarraDetalhe
        direita={
          itens.length ? (
            <BotaoIcone icone={selecionando ? 'close' : 'checkbox-outline'} rotulo={selecionando ? 'Sair da seleção' : 'Selecionar alertas'} onPress={() => (selecionando ? sairDaSelecao() : setSelecionando(true))} />
          ) : undefined
        }
      />
      <CabecalhoGrande titulo="Alertas" subtitulo={consulta.isPending ? ' ' : `${total} ${total === 1 ? 'alerta' : 'alertas'}${primeira ? ` · ${primeira.total_abertos} abertos na rede` : ''}`} />
      <View className="gap-3 pb-3">
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: 20, gap: 8 }}>
          {(primeira?.opcoes.status ?? STATUS_PADRAO).map((o) => (
            <Chip key={o.valor} rotulo={o.rotulo} ativo={status === o.valor} onPress={() => trocarFiltro(() => setStatus(o.valor))} />
          ))}
        </ScrollView>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: 20, gap: 8 }}>
          <Chip rotulo="Todos os tipos" ativo={!tipo} onPress={() => trocarFiltro(() => setTipo(''))} />
          {(primeira?.por_tipo ?? []).map((o) => (
            <Chip key={o.valor} rotulo={o.abertos ? `${o.rotulo} (${o.abertos})` : o.rotulo} ativo={tipo === o.valor} onPress={() => trocarFiltro(() => setTipo(o.valor))} />
          ))}
        </ScrollView>
        <View className="px-5">
          <Seletor rotulo="Loja" placeholder="Todas as lojas" itens={lojas} valor={loja} aoEscolher={(v) => trocarFiltro(() => setLoja(v))} carregando={consulta.isPending && !primeira} />
        </View>
        {selecionando ? (
          <View className="px-5">
            <Cartao style={{ padding: 14, gap: 10, borderColor: marca[500] }}>
              <View className="flex-row flex-wrap items-center gap-2">
                <Texto variante="corpoForte" className="flex-1">
                  {quantos ? `${quantos} ${todosDoFiltro ? 'no filtro' : 'marcado(s)'}` : 'Toque nos alertas para marcar'}
                </Texto>
                <Chip
                  rotulo={todosDoFiltro ? `Todos do filtro (${total})` : 'Marcar todos do filtro'}
                  ativo={todosDoFiltro}
                  onPress={() => {
                    setMarcados(new Set());
                    setTodosDoFiltro((v) => !v);
                  }}
                />
              </View>
              {pedindoMotivo ? (
                <View className="gap-2">
                  <Texto variante="legenda" style={{ color: cores.texto2 }}>
                    Por que foram falsos alarmes? É com isso que a análise aprende.
                  </Texto>
                  <View className="flex-row flex-wrap gap-2">
                    {(primeira?.opcoes.motivos_falso ?? []).map((o) => (
                      <Chip key={o.valor} rotulo={o.rotulo} ativo={motivo === o.valor} onPress={() => setMotivo(o.valor)} />
                    ))}
                  </View>
                </View>
              ) : null}
              <View className="flex-row flex-wrap gap-2">
                <Botao titulo="Em análise" icone="eye-outline" tamanho="sm" variante="secundario" desativado={!quantos || lote.isPending} onPress={() => void aplicar('ANALISE')} />
                <Botao titulo="Falso alarme" icone="close-circle-outline" tamanho="sm" variante="secundario" desativado={!quantos || lote.isPending || (pedindoMotivo && !motivo)} onPress={() => void aplicar('FALSO')} />
                <Botao titulo="Apagar" icone="trash-outline" tamanho="sm" variante="perigo" desativado={!quantos || lote.isPending} carregando={lote.isPending} onPress={() => void aplicar('apagar')} />
              </View>
              {lote.isError ? (
                <Texto variante="legenda" tom="perigo">
                  {mensagemDoErro(lote.error)}
                </Texto>
              ) : null}
            </Cartao>
          </View>
        ) : lote.data?.mensagem ? (
          <View className="px-5">
            <Texto variante="legenda" style={{ color: estado.sucesso }}>
              {lote.data.mensagem}
            </Texto>
          </View>
        ) : null}
      </View>
      {consulta.isPending ? (
        <View className="px-5 pt-1">
          <EsqueletoLista quantos={5} />
        </View>
      ) : consulta.isError && !itens.length ? (
        <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
      ) : (
        <FlatList
          data={itens}
          keyExtractor={(a) => String(a.id)}
          extraData={[selecionando, marcados, todosDoFiltro]}
          renderItem={({ item, index }) => (
            <Entrada indice={index < 10 ? index : 0}>
              <CartaoAlerta alerta={item} selecionado={selecionando ? todosDoFiltro || marcados.has(item.id) : undefined} aoMarcar={() => marcar(item.id)} />
            </Entrada>
          )}
          contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 4, paddingBottom: 40, gap: 12 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={
            <RefreshControl refreshing={consulta.isRefetching && !consulta.isFetchingNextPage} onRefresh={() => void consulta.refetch()} tintColor={marca[500]} colors={[marca[500]]} />
          }
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={
            <EstadoVazio
              icone="checkmark-circle-outline"
              titulo={status === 'abertos' ? 'Nenhum alerta aberto' : 'Nenhum alerta'}
              texto="Troque os filtros para ver outros alertas."
            />
          }
        />
      )}
    </Tela>
  );
}
