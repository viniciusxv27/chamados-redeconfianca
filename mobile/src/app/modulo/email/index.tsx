import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, FlatList, RefreshControl, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { caminhoBonito, corDaPasta, EscolherPasta, ICONE_PAPEL, irParaEscrever, ItemMensagem, numeroDaPasta, TelaConectar } from '@/components/modulos/email/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, BotaoIcone, CabecalhoGrande, Campo, Chip, EsqueletoLista, EstadoErro, EstadoVazio, Icone, type NomeIcone, Pressionavel, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { marca } from '@/constants/theme';
import { useAcao, useEstadoEmail, useLista, usePastas, useVigiarReconexao } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type Acao, type Desfazer, type EstadoEmail, type Filtro, type Pasta, TODAS_AS_PASTAS } from '@/services/modulos/email';

const FILTROS: { valor: Filtro; rotulo: string }[] = [
  { valor: '', rotulo: 'Todas' },
  { valor: 'nao_lidas', rotulo: 'Não lidas' },
  { valor: 'importantes', rotulo: 'Importantes' },
  { valor: 'anexos', rotulo: 'Com anexo' },
];

/** /email/ no app: conectar (se preciso) ou a caixa — pastas, filtros, busca, lista e ações em lote. */
export default function Email() {
  const estado = useEstadoEmail();
  if (estado.isPending) {
    return (
      <Tela>
        <BarraDetalhe />
        <CabecalhoGrande titulo="E-mail" />
        <View className="px-5">
          <EsqueletoLista quantos={5} />
        </View>
      </Tela>
    );
  }
  if (estado.isError || !estado.data) {
    return (
      <Tela>
        <BarraDetalhe />
        <CabecalhoGrande titulo="E-mail" />
        <EstadoErro mensagem={mensagemDoErro(estado.error)} aoTentar={() => void estado.refetch()} />
      </Tela>
    );
  }
  if (!estado.data.conectado) {
    return (
      <Tela>
        <BarraDetalhe />
        <TelaConectar estado={estado.data} />
      </Tela>
    );
  }
  return <Caixa estado={estado.data} />;
}

function Caixa({ estado }: { estado: EstadoEmail }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const params = useLocalSearchParams<{ pasta?: string }>();
  const [pasta, setPasta] = useState(params.pasta || 'INBOX');
  const [filtro, setFiltro] = useState<Filtro>('');
  const { texto, setTexto, busca } = useBuscaAdiada();
  // Busca em todas as pastas (webmail 09/12/2026); "Só em <pasta>" volta à busca de uma pasta (que lê o texto).
  // Guarda a busca em que a pessoa escolheu "Só em <pasta>": buscou outra coisa, volta para todas.
  const [soNaPastaPara, setSoNaPastaPara] = useState('');
  const emTodas = soNaPastaPara !== busca;
  const todas = emTodas && busca.length >= 2;
  const pastaDaLista = todas ? TODAS_AS_PASTAS : pasta;
  // A tela de pastas escolhe a pasta pela rota (/modulo/email?pasta=…).
  const [pedida, setPedida] = useState(params.pasta);
  if (params.pasta && params.pasta !== pedida) {
    setPedida(params.pasta);
    setPasta(params.pasta);
  }
  const [marcadas, setMarcadas] = useState<Set<number>>(new Set());
  const [mover, setMover] = useState(false);
  const [desfazer, setDesfazer] = useState<{ texto: string; volta: Desfazer } | null>(null);
  const relogio = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const pastas = usePastas(true);
  const filtroLista = useMemo(() => ({ pasta: pastaDaLista, busca, filtro }), [pastaDaLista, busca, filtro]);
  const consulta = useLista(filtroLista, true);
  const acao = useAcao();
  useVigiarReconexao(consulta.error ?? pastas.error ?? acao.error);

  const atual = pastas.data?.find((p) => p.id === pasta);
  const papel = atual?.papel ?? (pasta === 'INBOX' ? 'entrada' : '');
  const mensagens = useMemo(() => consulta.data?.pages.flatMap((p) => p.mensagens) ?? [], [consulta.data]);
  const total = consulta.data?.pages[0]?.total ?? 0;
  const selecionando = marcadas.size > 0 && !todas;

  // Chegou e-mail (a contagem da entrada mudou): a lista é lida de novo.
  const totalEntrada = pastas.data?.find((p) => p.id === 'INBOX')?.total;
  const refetchLista = consulta.refetch;
  const ultimoTotal = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (totalEntrada === undefined) return;
    if (ultimoTotal.current !== undefined && ultimoTotal.current !== totalEntrada && pasta === 'INBOX') void refetchLista();
    ultimoTotal.current = totalEntrada;
  }, [totalEntrada, pasta, refetchLista]);
  // As pastas (com as não lidas) são olhadas a cada minuto com a tela aberta.
  const refetchPastas = pastas.refetch;
  useEffect(() => {
    const id = setInterval(() => void refetchPastas(), 60_000);
    return () => clearInterval(id);
  }, [refetchPastas]);
  useEffect(() => () => clearTimeout(relogio.current), []);

  function trocarPasta(id: string) {
    setPasta(id);
    setSoNaPastaPara(busca);
    setMarcadas(new Set());
  }

  function alternar(uid: number) {
    setMarcadas((atual) => {
      const nova = new Set(atual);
      if (nova.has(uid)) nova.delete(uid);
      else nova.add(uid);
      return nova;
    });
  }

  function mostrarDesfazer(textoAviso: string, volta: Desfazer) {
    clearTimeout(relogio.current);
    setDesfazer({ texto: textoAviso, volta });
    relogio.current = setTimeout(() => setDesfazer(null), 8000);
  }

  function executar(qual: Acao, destino?: Pasta) {
    const uids = Array.from(marcadas);
    const fazer = () =>
      acao.mutate(
        { pasta, uids, acao: qual, destino: destino?.id },
        {
          onSuccess: (r) => {
            setMarcadas(new Set());
            const n = uids.length === 1 ? '1 mensagem' : `${uids.length} mensagens`;
            if (r.desfazer) {
              const onde = { lixeira: 'para a Lixeira', arquivo: 'para o Arquivo', spam: 'para o Spam', restaurar: 'para a Caixa de entrada', nao_spam: 'para a Caixa de entrada' }[qual as string] ?? `para ${destino?.nome ?? 'a pasta'}`;
              mostrarDesfazer(`${n} ${uids.length === 1 ? 'movida' : 'movidas'} ${onde}`, r.desfazer);
            } else if (r.resultado === 'apagada') {
              mostrarDesfazer(`${n} ${uids.length === 1 ? 'excluída' : 'excluídas'} para sempre`, null);
            }
          },
          onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
        },
      );
    if (qual === 'lixeira' && papel === 'lixeira') {
      Alert.alert('Excluir para sempre?', 'Na Lixeira, excluir apaga a mensagem do servidor. Não dá para desfazer.', [
        { text: 'Cancelar', style: 'cancel' },
        { text: 'Excluir', style: 'destructive', onPress: fazer },
      ]);
      return;
    }
    fazer();
  }

  function voltarAtras() {
    const volta = desfazer?.volta;
    if (!volta) return;
    clearTimeout(relogio.current);
    setDesfazer(null);
    acao.mutate({ pasta: volta.pasta, uids: volta.uids, acao: 'mover', destino: volta.destino }, { onError: (e) => Alert.alert('Não deu para desfazer', mensagemDoErro(e)) });
  }

  const marcadasLista = mensagens.filter((m) => marcadas.has(m.uid));
  const todasLidas = marcadasLista.length > 0 && marcadasLista.every((m) => m.lida);
  const todasImportantes = marcadasLista.length > 0 && marcadasLista.every((m) => m.sinalizada);

  // No menu de chips: o primeiro nível (sem as escondidas) e a pasta aberta, mesmo que seja subpasta ou escondida.
  // A árvore inteira (abrir subpastas, configurar, regras) fica na tela "Pastas".
  const chips = (pastas.data ?? [{ id: 'INBOX', nome: 'Caixa de entrada', papel: 'entrada', nao_lidas: 0, total: 0, caminho: 'INBOX', nivel: 0 } as Pasta]).filter(
    (p) => p.id === pasta || (!p.pai && !p.config?.escondida),
  );
  const contas = estado.contas ?? [];

  const cabecalho = (
    <View style={{ marginHorizontal: -20 }}>
      <CabecalhoGrande titulo={todas ? 'Busca em todas as pastas' : atual ? caminhoBonito(atual) : 'E-mail'} />
      <View style={{ gap: 14, paddingBottom: 12 }}>
        <Pressionavel
          onPress={() => router.push('/modulo/email/contas' as Href)}
          accessibilityLabel={`Conta ${estado.conta?.email ?? ''}. Trocar de e-mail ou adicionar outro`}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', marginHorizontal: 20, marginTop: -8 }}>
          <Icone nome="person-circle-outline" tamanho={18} cor={marca[500]} />
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {estado.conta?.email ?? ''}
          </Texto>
          <Icone nome="chevron-down" tamanho={14} cor={cores.texto3} />
          {contas.length > 1 ? (
            <Texto variante="legenda" tom="marca">
              {`${contas.length} e-mails`}
            </Texto>
          ) : null}
        </Pressionavel>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }}>
          <Pressionavel
            onPress={() => router.push({ pathname: '/modulo/email/pastas' as Href as never, params: { atual: pasta } })}
            accessibilityLabel="Todas as pastas, subpastas e regras"
            style={{ flexDirection: 'row', alignItems: 'center', gap: 6, height: 36, paddingHorizontal: 14, borderRadius: 18, backgroundColor: cores.superficie2, borderWidth: 1, borderColor: cores.borda }}>
            <Icone nome="folder-open-outline" tamanho={16} cor={marca[500]} />
            <Texto variante="legenda">Pastas</Texto>
          </Pressionavel>
          {chips.map((p) => (
            <ChipPasta key={p.id} pasta={p} ativo={p.id === pasta && !todas} onPress={() => trocarPasta(p.id)} />
          ))}
        </ScrollView>
        <View style={{ paddingHorizontal: 20 }}>
          <Campo icone="search" placeholder="Buscar em todas as pastas" value={texto} onChangeText={setTexto} returnKeyType="search" autoCorrect={false} autoCapitalize="none" clearButtonMode="while-editing" />
        </View>
        {busca.length >= 2 ? (
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }}>
            <Chip rotulo="Todas as pastas" ativo={emTodas} onPress={() => setSoNaPastaPara('')} />
            <Chip rotulo={`Só em ${atual ? caminhoBonito(atual) : 'Caixa de entrada'} (lê o texto)`} ativo={!emTodas} onPress={() => setSoNaPastaPara(busca)} />
          </ScrollView>
        ) : null}
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }}>
          {FILTROS.map((f) => (
            <Chip key={f.valor || 'todas'} rotulo={f.rotulo} ativo={filtro === f.valor} onPress={() => setFiltro(f.valor)} />
          ))}
        </ScrollView>
        <View style={{ paddingHorizontal: 20, flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <Texto variante="legenda" tom="fraco" className="flex-1">
            {consulta.isPending ? 'Carregando…' : `${total} ${total === 1 ? 'mensagem' : 'mensagens'}${busca ? (todas ? ' encontradas em todas as pastas' : ' encontradas') : ''}`}
          </Texto>
          {consulta.buscandoNoTexto ? (
            <Texto variante="legenda" tom="marca">
              Procurando no texto…
            </Texto>
          ) : null}
        </View>
      </View>
    </View>
  );

  return (
    <Tela>
      {selecionando ? (
        <BarraSelecao
          quantas={marcadas.size}
          aoCancelar={() => setMarcadas(new Set())}
          aoTodas={() => setMarcadas(new Set(mensagens.map((m) => m.uid)))}
        />
      ) : (
        <BarraDetalhe
          direita={
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <BotaoIcone icone="stats-chart-outline" rotulo="Visão geral" onPress={() => router.push('/modulo/email/resumo' as Href)} />
              <BotaoIcone icone="settings-outline" rotulo="Configurações do e-mail" onPress={() => router.push('/modulo/email/preferencias' as Href)} />
            </View>
          }
        />
      )}
      {consulta.isPending && !mensagens.length ? (
        <ScrollView contentContainerStyle={{ paddingHorizontal: 20 }}>
          {cabecalho}
          <EsqueletoLista quantos={5} />
        </ScrollView>
      ) : consulta.isError && !mensagens.length ? (
        <ScrollView contentContainerStyle={{ paddingHorizontal: 20 }}>
          {cabecalho}
          <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
        </ScrollView>
      ) : (
        <FlatList
          data={mensagens}
          keyExtractor={(m) => `${m.pasta ?? pasta}:${m.uid}`}
          renderItem={({ item }) => {
            // Na busca em todas as pastas cada mensagem diz de que pasta é (e abre dentro dela).
            const daPasta = item.pasta ?? pasta;
            const papelItem = item.papel ?? papel;
            return (
              <ItemMensagem
                m={item}
                papel={papelItem}
                selecionada={marcadas.has(item.uid)}
                selecionando={selecionando}
                onLongPress={() => {
                  if (!todas) alternar(item.uid);
                }}
                onPress={() => {
                  if (selecionando) alternar(item.uid);
                  else if (papelItem === 'rascunhos' || item.rascunho) irParaEscrever({ rascunho_pasta: daPasta, rascunho_uid: item.uid });
                  else router.push({ pathname: '/modulo/email/[uid]' as Href as never, params: { uid: String(item.uid), pasta: daPasta } });
                }}
              />
            );
          }}
          ListHeaderComponent={cabecalho}
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={
            <EstadoVazio
              icone={busca || filtro ? 'search-outline' : 'mail-open-outline'}
              titulo={busca || filtro ? 'Nada encontrado' : 'Pasta vazia'}
              texto={busca || filtro ? 'Tente outra busca ou outro filtro.' : 'Quando chegar mensagem, ela aparece aqui.'}
            />
          }
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 120 + insets.bottom, gap: 8 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={
            <RefreshControl
              refreshing={consulta.isRefetching && !consulta.isFetchingNextPage}
              onRefresh={() => {
                void consulta.refetch();
                void pastas.refetch();
              }}
              tintColor={marca[500]}
              colors={[marca[500]]}
            />
          }
          keyboardDismissMode="on-drag"
          keyboardShouldPersistTaps="handled"
        />
      )}

      {desfazer ? (
        <View
          style={{
            position: 'absolute',
            left: 16,
            right: 16,
            bottom: (selecionando ? 92 : 96) + insets.bottom,
            flexDirection: 'row',
            alignItems: 'center',
            gap: 12,
            paddingVertical: 12,
            paddingHorizontal: 16,
            borderRadius: 14,
            backgroundColor: '#1F2937',
          }}>
          <Texto variante="legenda" tom="branco" className="flex-1">
            {desfazer.texto}
          </Texto>
          {desfazer.volta ? (
            <Pressionavel onPress={voltarAtras} hitSlop={10}>
              <Texto variante="corpoForte" style={{ color: marca[300] }}>
                Desfazer
              </Texto>
            </Pressionavel>
          ) : null}
        </View>
      ) : null}

      {selecionando ? (
        <View
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 0,
            paddingBottom: Math.max(insets.bottom, 12),
            paddingTop: 10,
            paddingHorizontal: 8,
            flexDirection: 'row',
            justifyContent: 'space-around',
            backgroundColor: cores.superficie,
            borderTopWidth: 1,
            borderTopColor: cores.borda,
          }}>
          <BotaoLote icone={todasLidas ? 'mail-unread-outline' : 'mail-open-outline'} rotulo={todasLidas ? 'Não lida' : 'Lida'} onPress={() => executar(todasLidas ? 'nao_lida' : 'lida')} />
          <BotaoLote icone={todasImportantes ? 'star' : 'star-outline'} rotulo="Importante" onPress={() => executar(todasImportantes ? 'tirar_sinal' : 'sinalizar')} />
          <BotaoLote icone="folder-open-outline" rotulo="Mover" onPress={() => setMover(true)} />
          {papel === 'lixeira' || papel === 'spam' ? (
            <BotaoLote icone="arrow-undo-outline" rotulo="Restaurar" onPress={() => executar('restaurar')} />
          ) : papel !== 'arquivo' ? (
            <BotaoLote icone="archive-outline" rotulo="Arquivar" onPress={() => executar('arquivo')} />
          ) : null}
          <BotaoLote icone="trash-outline" rotulo="Excluir" perigo onPress={() => executar('lixeira')} />
        </View>
      ) : (
        <Pressionavel
          onPress={() => irParaEscrever({ modo: 'novo' })}
          vibrar
          accessibilityLabel="Escrever e-mail"
          style={{
            position: 'absolute',
            right: 20,
            bottom: 24 + insets.bottom,
            flexDirection: 'row',
            alignItems: 'center',
            gap: 8,
            height: 56,
            paddingHorizontal: 20,
            borderRadius: 28,
            backgroundColor: marca[500],
            shadowColor: '#000',
            shadowOpacity: 0.2,
            shadowRadius: 10,
            shadowOffset: { width: 0, height: 4 },
            elevation: 6,
          }}>
          <Icone nome="create-outline" tamanho={22} cor="#FFFFFF" />
          <Texto variante="corpoForte" tom="branco">
            Escrever
          </Texto>
        </Pressionavel>
      )}

      <EscolherPasta
        visivel={mover}
        titulo="Mover para"
        pastas={pastas.data ?? []}
        atual={pasta}
        aoFechar={() => setMover(false)}
        aoEscolher={(p) => {
          setMover(false);
          executar('mover', p);
        }}
      />
    </Tela>
  );
}

function ChipPasta({ pasta, ativo, onPress }: { pasta: Pasta; ativo: boolean; onPress: () => void }) {
  const cores = useCores();
  const numero = numeroDaPasta(pasta);
  return (
    <Pressionavel
      onPress={onPress}
      accessibilityLabel={`${pasta.nome}${numero ? `, ${numero}` : ''}`}
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: 6,
        height: 36,
        paddingHorizontal: 14,
        borderRadius: 18,
        backgroundColor: ativo ? marca[500] : cores.superficie,
        borderWidth: 1,
        borderColor: ativo ? marca[500] : cores.borda,
      }}>
      <Icone nome={ICONE_PAPEL[pasta.papel] ?? 'folder-outline'} tamanho={16} cor={ativo ? '#FFFFFF' : corDaPasta(pasta)} />
      <Texto variante="legenda" style={{ color: ativo ? '#FFFFFF' : cores.texto }}>
        {pasta.pai ? caminhoBonito(pasta) : pasta.nome}
      </Texto>
      {numero ? (
        <View style={{ minWidth: 20, height: 20, paddingHorizontal: 6, borderRadius: 10, backgroundColor: ativo ? '#FFFFFF' : corDaPasta(pasta), alignItems: 'center', justifyContent: 'center' }}>
          <Texto variante="legenda" style={{ fontSize: 11, lineHeight: 14, color: ativo ? marca[600] : '#FFFFFF' }}>
            {numero > 99 ? '99+' : String(numero)}
          </Texto>
        </View>
      ) : null}
    </Pressionavel>
  );
}

function BarraSelecao({ quantas, aoCancelar, aoTodas }: { quantas: number; aoCancelar: () => void; aoTodas: () => void }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 16, height: 56 }}>
      <BotaoIcone icone="close" rotulo="Cancelar seleção" onPress={aoCancelar} />
      <Texto variante="titulo3" className="flex-1">
        {quantas === 1 ? '1 selecionada' : `${quantas} selecionadas`}
      </Texto>
      <Pressionavel onPress={aoTodas} hitSlop={10}>
        <Texto variante="corpoForte" tom="marca">
          Todas
        </Texto>
      </Pressionavel>
    </View>
  );
}

function BotaoLote({ icone, rotulo, onPress, perigo }: { icone: NomeIcone; rotulo: string; onPress: () => void; perigo?: boolean }) {
  const cores = useCores();
  return (
    <Pressionavel onPress={onPress} vibrar style={{ alignItems: 'center', gap: 4, minWidth: 60, paddingVertical: 4 }} accessibilityLabel={rotulo}>
      <Icone nome={icone} tamanho={22} cor={perigo ? '#EF4444' : marca[500]} />
      <Texto variante="legenda" style={{ fontSize: 11, color: perigo ? '#EF4444' : cores.texto2 }}>
        {rotulo}
      </Texto>
    </Pressionavel>
  );
}
