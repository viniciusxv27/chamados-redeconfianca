import { router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, FlatList, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Marcavel } from '@/components/modulos/mercadinho/formulario';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, EsqueletoLista, EstadoErro, Tela, Texto } from '@/components/ui';
import { useCapacitacao, useSalvarCapacitacao } from '@/hooks/modulos/cursos';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';

const normal = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** Quem precisa fazer a capacitação inicial (cursos/capacitacao.html). Quem já mandou comprovante não sai da lista. */
export default function Capacitacao() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const cursoId = Number(id) || 0;
  const { data, isPending, error, refetch } = useCapacitacao(cursoId);
  const salvar = useSalvarCapacitacao(cursoId);
  const [escolhidos, setMarcados] = useState<Set<number> | null>(null);
  const [busca, setBusca] = useState('');
  const [soMarcados, setSoMarcados] = useState(false);
  const insets = useSafeAreaInsets();
  const cores = useCores();

  // Sem mexer, vale o que está gravado.
  const marcados = useMemo(() => escolhidos ?? new Set((data?.pessoas ?? []).filter((p) => p.marcado).map((p) => p.id)), [escolhidos, data]);

  const lista = useMemo(() => {
    const termo = normal(busca.trim());
    return (data?.pessoas ?? []).filter((p) => (!soMarcados || marcados.has(p.id)) && (!termo || normal(p.nome).includes(termo) || normal(p.loja).includes(termo)));
  }, [data, busca, soMarcados, marcados]);

  const alternar = (pid: number, v: boolean) =>
    setMarcados(() => {
      const n = new Set(marcados);
      if (v) n.add(pid);
      else n.delete(pid);
      return n;
    });

  const enviar = () =>
    salvar.mutate([...marcados], {
      onSuccess: (r) => Alert.alert('Capacitação', r.mensagem, [{ text: 'OK', onPress: () => router.back() }]),
      onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)),
    });

  return (
    <Tela>
      <BarraDetalhe />
      <CabecalhoGrande titulo="Quem precisa fazer" subtitulo={data?.curso.titulo ?? 'Capacitação inicial'} />
      <View className="gap-3 px-5 pb-3">
        <Campo icone="search" placeholder="Buscar pessoa ou loja" value={busca} onChangeText={setBusca} autoCorrect={false} />
        <Marcavel rotulo="Mostrar só os marcados" marcado={soMarcados} aoMudar={setSoMarcados}>
          <Texto variante="legenda">{`Mostrar só os marcados (${marcados.size})`}</Texto>
        </Marcavel>
      </View>
      {isPending ? (
        <View className="px-5">
          <EsqueletoLista quantos={6} />
        </View>
      ) : error ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : (
        <FlatList
          data={lista}
          keyExtractor={(p) => String(p.id)}
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 120 }}
          keyboardDismissMode="on-drag"
          renderItem={({ item: p }) => (
            <View style={{ borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
              <Marcavel rotulo={p.nome} marcado={marcados.has(p.id)} desativado={p.com_envio && marcados.has(p.id)} aoMudar={(v) => alternar(p.id, v)}>
                <Texto variante="corpo" numberOfLines={1}>
                  {p.nome}
                </Texto>
                <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                  {p.com_envio ? `${p.loja} · já mandou comprovante` : p.loja}
                </Texto>
              </Marcavel>
            </View>
          )}
        />
      )}
      <View style={{ position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: 20, paddingTop: 12, paddingBottom: insets.bottom + 12, backgroundColor: cores.superficie, borderTopWidth: 1, borderTopColor: cores.borda }}>
        <Botao titulo={`Salvar (${marcados.size} pessoa${marcados.size === 1 ? '' : 's'})`} icone="checkmark" tamanho="lg" carregando={salvar.isPending} desativado={!data} onPress={enviar} />
      </View>
    </Tela>
  );
}
