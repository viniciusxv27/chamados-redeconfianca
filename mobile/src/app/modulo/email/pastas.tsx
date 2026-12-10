/**
 * Pastas do e-mail em árvore (webmail 09/12/2026): subpastas recolhidas até abrir pela seta, menu de cada
 * pasta (nova subpasta, configurar, renomear, mover, subir/descer, apagar), "Mostrar N pastas escondidas"
 * e o atalho para as regras. Tocar no nome abre a pasta na caixa.
 */
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, Modal, ScrollView, Switch, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { TelaModulo } from '@/components/modulos/comum';
import { corDaPasta, EscolherPasta, FolhaOpcoes, ICONE_PAPEL, maesDe, numeroDaPasta, pastasDoMenu, PedirTexto } from '@/components/modulos/email/pecas';
import { Botao, EstadoVazio, Icone, Pressionavel, Segmentado, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useOrganizar, usePastas, useVigiarReconexao } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type Contador, CORES_PASTA, email, type Pasta } from '@/services/modulos/email';

function doSistema(p: Pasta) {
  return Boolean(p.papel) || p.id.toUpperCase() === 'INBOX';
}

function entrada(p: Pasta) {
  return p.id.toUpperCase() === 'INBOX' || p.papel === 'entrada';
}

type Pedido = { tipo: 'nova'; pai: Pasta | null } | { tipo: 'renomear'; pasta: Pasta } | null;

export default function PastasEmail() {
  const params = useLocalSearchParams<{ atual?: string }>();
  const cores = useCores();
  const pastas = usePastas(true);
  useVigiarReconexao(pastas.error);
  const lista = useMemo(() => pastas.data ?? [], [pastas.data]);
  const [abertas, setAbertas] = useState<Set<string>>(() => new Set());
  const [jaAbriuAtual, setJaAbriuAtual] = useState(false);
  const [verEscondidas, setVerEscondidas] = useState(false);
  const [menu, setMenu] = useState<Pasta | null>(null);
  const [pedido, setPedido] = useState<Pedido>(null);
  const [mover, setMover] = useState<Pasta | null>(null);
  const [configurar, setConfigurar] = useState<Pasta | null>(null);

  // A pasta aberta na caixa já vem com o caminho até ela aberto.
  if (!jaAbriuAtual && lista.length && params.atual) {
    setJaAbriuAtual(true);
    const maes = maesDe(lista, params.atual);
    if (maes.length) setAbertas(new Set(maes.map((m) => m.id)));
  }

  const criar = useOrganizar((a: { nome: string; pai: string }) => email.criarPasta(a.nome, a.pai));
  const renomear = useOrganizar((a: { pasta: string; nome: string }) => email.renomearPasta(a.pasta, a.nome));
  const apagar = useOrganizar((pasta: string) => email.apagarPasta(pasta));
  const moverPasta = useOrganizar((a: { pasta: string; pai: string }) => email.moverPasta(a.pasta, a.pai));
  const ordenar = useOrganizar((a: { pasta: string; direcao: 'subir' | 'descer' }) => email.ordenarPasta(a.pasta, a.direcao));

  const visiveis = pastasDoMenu(lista, abertas, verEscondidas);
  const escondidas = lista.filter((p) => p.config?.escondida).length;

  function alternar(id: string) {
    setAbertas((a) => {
      const nova = new Set(a);
      if (nova.has(id)) nova.delete(id);
      else nova.add(id);
      return nova;
    });
  }

  function abrir(p: Pasta) {
    router.dismissTo({ pathname: '/modulo/email', params: { pasta: p.id } } as unknown as Href);
  }

  const falhou = (titulo: string) => (e: unknown) => Alert.alert(titulo, mensagemDoErro(e));

  function opcoes(p: Pasta) {
    const sistema = doSistema(p);
    const sistemaTopo = sistema && !p.pai;
    return [
      { rotulo: 'Abrir', icone: 'open-outline' as const, aoTocar: () => abrir(p) },
      { rotulo: 'Nova subpasta', icone: 'add-circle-outline' as const, aoTocar: () => setPedido({ tipo: 'nova', pai: p }) },
      { rotulo: 'Configurar', icone: 'options-outline' as const, aoTocar: () => setConfigurar(p) },
      { rotulo: 'Renomear', icone: 'create-outline' as const, desativado: sistema, aoTocar: () => setPedido({ tipo: 'renomear', pasta: p }) },
      { rotulo: 'Mover para outra pasta', icone: 'folder-open-outline' as const, desativado: sistema, aoTocar: () => setMover(p) },
      { rotulo: 'Subir', icone: 'arrow-up-outline' as const, desativado: sistemaTopo, aoTocar: () => ordenar.mutate({ pasta: p.id, direcao: 'subir' }, { onError: falhou('Não deu para subir') }) },
      { rotulo: 'Descer', icone: 'arrow-down-outline' as const, desativado: sistemaTopo, aoTocar: () => ordenar.mutate({ pasta: p.id, direcao: 'descer' }, { onError: falhou('Não deu para descer') }) },
      {
        rotulo: 'Regra: e-mails que vão sempre para cá',
        icone: 'funnel-outline' as const,
        desativado: entrada(p),
        aoTocar: () => router.push({ pathname: '/modulo/email/regras' as Href as never, params: { pasta: p.id } }),
      },
      {
        rotulo: 'Apagar',
        icone: 'trash-outline' as const,
        perigo: true,
        desativado: sistema,
        aoTocar: () =>
          Alert.alert(`Apagar "${p.nome}"?`, 'Só pasta vazia (e sem subpastas) pode ser apagada. As regras que levavam e-mails para ela são apagadas junto.', [
            { text: 'Cancelar', style: 'cancel' },
            { text: 'Apagar', style: 'destructive', onPress: () => apagar.mutate(p.id, { onError: falhou('Não deu para apagar') }) },
          ]),
      },
    ];
  }

  return (
    <TelaModulo
      titulo="Pastas"
      subtitulo="Toque para abrir; ⋯ para organizar"
      carregando={pastas.isPending}
      erro={pastas.error}
      aoAtualizar={() => void pastas.refetch()}
      atualizando={pastas.isRefetching}>
      <View style={{ flexDirection: 'row', gap: 10 }}>
        <View style={{ flex: 1 }}>
          <Botao titulo="Nova pasta" icone="add" variante="secundario" onPress={() => setPedido({ tipo: 'nova', pai: null })} />
        </View>
        <View style={{ flex: 1 }}>
          <Botao titulo="Regras" icone="funnel-outline" variante="secundario" onPress={() => router.push('/modulo/email/regras' as Href)} />
        </View>
      </View>

      {!visiveis.length ? (
        <EstadoVazio icone="folder-open-outline" titulo="Nenhuma pasta" texto="As pastas do seu e-mail aparecem aqui." />
      ) : (
        <View style={{ gap: 2 }}>
          {visiveis.map((p) => {
            const numero = numeroDaPasta(p);
            const aberta = abertas.has(p.id);
            return (
              <View key={p.id} style={{ flexDirection: 'row', alignItems: 'center', paddingLeft: (p.nivel || 0) * 18, opacity: p.config?.escondida ? 0.55 : 1 }}>
                <Pressionavel
                  onPress={() => (p.filhas ? alternar(p.id) : undefined)}
                  disabled={!p.filhas}
                  accessibilityLabel={p.filhas ? `${aberta ? 'Recolher' : 'Abrir'} as subpastas de ${p.nome}` : undefined}
                  hitSlop={8}
                  style={{ width: 28, height: 44, alignItems: 'center', justifyContent: 'center' }}>
                  {p.filhas ? <Icone nome={aberta ? 'chevron-down' : 'chevron-forward'} tamanho={16} cor={cores.texto3} /> : null}
                </Pressionavel>
                <Pressionavel
                  onPress={() => abrir(p)}
                  onLongPress={() => setMenu(p)}
                  accessibilityLabel={`Abrir ${p.nome}${numero ? `, ${numero}` : ''}`}
                  style={{
                    flex: 1,
                    flexDirection: 'row',
                    alignItems: 'center',
                    gap: 10,
                    paddingVertical: 12,
                    paddingHorizontal: 10,
                    borderRadius: 12,
                    backgroundColor: p.id === params.atual ? cores.superficie2 : 'transparent',
                  }}>
                  <Icone nome={ICONE_PAPEL[p.papel] ?? 'folder-outline'} tamanho={20} cor={corDaPasta(p)} />
                  <Texto variante="corpo" className="flex-1" numberOfLines={1}>
                    {p.nome}
                  </Texto>
                  {p.config?.escondida ? <Icone nome="eye-off-outline" tamanho={15} cor={cores.texto3} /> : null}
                  {numero ? (
                    <Texto variante="legenda" style={{ color: corDaPasta(p) }}>
                      {numero > 999 ? '999+' : String(numero)}
                    </Texto>
                  ) : null}
                </Pressionavel>
                <Pressionavel onPress={() => setMenu(p)} hitSlop={8} accessibilityLabel={`Opções da pasta ${p.nome}`} style={{ width: 40, height: 44, alignItems: 'center', justifyContent: 'center' }}>
                  <Icone nome="ellipsis-horizontal" tamanho={18} cor={cores.texto2} />
                </Pressionavel>
              </View>
            );
          })}
        </View>
      )}

      {escondidas ? (
        <Pressionavel onPress={() => setVerEscondidas((v) => !v)} style={{ alignSelf: 'flex-start', paddingVertical: 6 }}>
          <Texto variante="legenda" tom="marca">
            {verEscondidas ? 'Esconder as pastas escondidas' : `Mostrar ${escondidas} ${escondidas === 1 ? 'pasta escondida' : 'pastas escondidas'}`}
          </Texto>
        </Pressionavel>
      ) : null}

      <FolhaOpcoes visivel={menu !== null} titulo={menu?.nome ?? ''} opcoes={menu ? opcoes(menu) : []} aoFechar={() => setMenu(null)} />

      <PedirTexto
        visivel={pedido !== null}
        titulo={pedido?.tipo === 'renomear' ? `Renomear "${pedido.pasta.nome}"` : pedido?.pai ? `Nova subpasta em "${pedido.pai.nome}"` : 'Nova pasta'}
        rotulo="Nome da pasta"
        inicial={pedido?.tipo === 'renomear' ? pedido.pasta.nome : ''}
        botao={pedido?.tipo === 'renomear' ? 'Renomear' : 'Criar'}
        carregando={criar.isPending || renomear.isPending}
        aoFechar={() => setPedido(null)}
        aoConfirmar={(nome) => {
          if (!pedido) return;
          if (pedido.tipo === 'renomear') {
            renomear.mutate({ pasta: pedido.pasta.id, nome }, { onSuccess: () => setPedido(null), onError: falhou('Não deu para renomear') });
          } else {
            const pai = pedido.pai;
            criar.mutate(
              { nome, pai: pai?.id ?? '' },
              {
                onSuccess: () => {
                  if (pai) setAbertas((a) => new Set(a).add(pai.id));
                  setPedido(null);
                },
                onError: falhou('Não deu para criar'),
              },
            );
          }
        }}
      />

      <EscolherPasta
        visivel={mover !== null}
        titulo={`Mover "${mover?.nome ?? ''}" para`}
        pastas={[{ id: '', nome: 'Primeiro nível (fora de qualquer pasta)', caminho: '', nivel: 0, papel: '', total: 0, nao_lidas: 0 }, ...lista.filter((p) => p.id !== mover?.id)]}
        atual={mover?.pai ?? ''}
        aoFechar={() => setMover(null)}
        aoEscolher={(destino) => {
          const p = mover;
          setMover(null);
          if (p) moverPasta.mutate({ pasta: p.id, pai: destino.id }, { onError: falhou('Não deu para mover') });
        }}
      />

      {configurar ? <ConfigurarPasta key={configurar.id} pasta={configurar} aoFechar={() => setConfigurar(null)} /> : null}
    </TelaModulo>
  );
}

const CONTADORES: { valor: Contador; rotulo: string }[] = [
  { valor: 'nao_lidas', rotulo: 'Não lidas' },
  { valor: 'total', rotulo: 'Total' },
  { valor: 'nenhum', rotulo: 'Nenhum' },
];

/** "Configurar" da pasta: cor, número ao lado e esconder do menu (a entrada nunca some). */
function ConfigurarPasta({ pasta, aoFechar }: { pasta: Pasta; aoFechar: () => void }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const [cor, setCor] = useState(pasta.config?.cor ?? '');
  const [contador, setContador] = useState<Contador>(pasta.config?.contador ?? 'nao_lidas');
  const [escondida, setEscondida] = useState(Boolean(pasta.config?.escondida));
  const salvar = useOrganizar((c: { cor: string; contador: Contador; escondida: boolean }) => email.configurarPasta(pasta.id, c));
  return (
    <Modal visible transparent animationType="slide" onRequestClose={aoFechar}>
      <Pressionavel onPress={aoFechar} escala={1} style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.4)' }} accessibilityLabel="Fechar">
        <View />
      </Pressionavel>
      <ScrollView
        style={{ flexGrow: 0, backgroundColor: cores.superficie, borderTopLeftRadius: 24, borderTopRightRadius: 24 }}
        contentContainerStyle={{ padding: 20, gap: 16, paddingBottom: Math.max(insets.bottom, 20) }}>
        <Texto variante="titulo3" numberOfLines={1}>{`Configurar "${pasta.nome}"`}</Texto>
        <View style={{ gap: 8 }}>
          <Texto variante="rotulo" tom="fraco">
            Cor
          </Texto>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10 }}>
            {CORES_PASTA.map((c) => (
              <Pressionavel
                key={c || 'padrao'}
                onPress={() => setCor(c)}
                accessibilityLabel={c ? `Cor ${c}` : 'Cor padrão'}
                style={{
                  width: 36,
                  height: 36,
                  borderRadius: 18,
                  backgroundColor: c || cores.superficie2,
                  borderWidth: cor === c ? 3 : 1,
                  borderColor: cor === c ? cores.texto : cores.borda,
                  alignItems: 'center',
                  justifyContent: 'center',
                }}>
                {c ? null : <Icone nome="close" tamanho={16} cor={cores.texto3} />}
              </Pressionavel>
            ))}
          </View>
        </View>
        <View style={{ gap: 8 }}>
          <Texto variante="rotulo" tom="fraco">
            Número ao lado
          </Texto>
          <Segmentado<Contador> opcoes={CONTADORES} valor={contador} aoMudar={setContador} />
        </View>
        {entrada(pasta) ? (
          <Texto variante="legenda" tom="fraco">
            A Caixa de entrada fica sempre no menu.
          </Texto>
        ) : (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <View style={{ flex: 1 }}>
              <Texto variante="corpo">Esconder do menu</Texto>
              <Texto variante="legenda" tom="fraco">
                {'Volta pelo "Mostrar pastas escondidas".'}
              </Texto>
            </View>
            <Switch value={escondida} onValueChange={setEscondida} trackColor={{ true: marca[500] }} />
          </View>
        )}
        <Botao
          titulo="Salvar"
          icone="checkmark-outline"
          carregando={salvar.isPending}
          onPress={() => salvar.mutate({ cor, contador, escondida }, { onSuccess: aoFechar, onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)) })}
        />
      </ScrollView>
    </Modal>
  );
}
