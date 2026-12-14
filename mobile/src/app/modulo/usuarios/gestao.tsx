/** Gestão de usuários — o painel /users/manage/: o que é nativo abre aqui; o resto, a página do portal dentro do app. */
import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Cartao, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useCapacidadesGestao } from '@/hooks/modulos/usuarios';
import { useCores } from '@/providers/tema';
import { abrirNoPortal } from '@/utils/links';

export default function GestaoUsuarios() {
  const { data, isPending, error, refetch, isRefetching } = useCapacidadesGestao();
  return (
    <TelaModulo titulo="Gestão" subtitulo="Usuários" carregando={isPending} erro={error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          <Cartao style={{ overflow: 'hidden' }}>
            {data.pre_cadastro ? <Item icone="person-add-outline" rotulo="Pré-cadastro" sub="Criar, mandar o link, aprovar ou reprovar" onPress={() => router.push('/modulo/usuarios/pre-cadastro' as Href)} /> : null}
            {data.grupos ? <Item icone="people-circle-outline" rotulo="Grupos de comunicação" sub="Criar, membros e excluir" onPress={() => router.push('/modulo/usuarios/grupos' as Href)} /> : null}
            {data.categorias ? <Item icone="pricetags-outline" rotulo="Empresa e cargo" sub="Renomear ou excluir as opções do cadastro" onPress={() => router.push('/modulo/usuarios/categorias' as Href)} /> : null}
          </Cartao>
          <View style={{ gap: 8 }}>
            <Texto variante="rotulo" tom="fraco" className="px-1">
              No portal (dentro do app)
            </Texto>
            <Cartao style={{ overflow: 'hidden' }}>
              {data.no_portal.map((p) => (
                <Item key={p.caminho} icone="globe-outline" rotulo={p.rotulo} onPress={() => abrirNoPortal(p.caminho, p.rotulo)} />
              ))}
            </Cartao>
          </View>
        </>
      ) : null}
    </TelaModulo>
  );
}

function Item({ icone, rotulo, sub, onPress }: { icone: NomeIcone; rotulo: string; sub?: string; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel onPress={onPress} escala={0.985} accessibilityLabel={rotulo} style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 16, paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
      <Icone nome={icone} tamanho={21} cor={marca[500]} />
      <View className="flex-1">
        <Texto variante="corpoForte">{rotulo}</Texto>
        {sub ? (
          <Texto variante="legenda" tom="fraco">
            {sub}
          </Texto>
        ) : null}
      </View>
      <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
    </Pressionavel>
  );
}
