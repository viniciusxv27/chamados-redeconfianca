import * as Haptics from 'expo-haptics';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { Aviso, CampoData, dataDoIso, isoDaData } from '@/components/modulos/impulso/form';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, EsqueletoDetalhe, EstadoErro, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { usePedidoDuplicacao, usePedirDuplicacao } from '@/hooks/modulos/impulso';
import { mensagemDoErro } from '@/services/api';
import type { PedidoDuplicacao } from '@/services/modulos/impulso';

/**
 * Pedir ao gestor para duplicar a atividade (/impulso/metas/<id>/duplicar/solicitar/): quem não edita a
 * meta pede a cópia para si, com título, prazo e gestor; ela nasce como solicitação.
 */
export default function PedirDuplicacao() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data, isPending, isError, error, refetch } = usePedidoDuplicacao(numero);
  return (
    <Tela>
      <BarraDetalhe titulo="Pedir cópia" />
      {isPending ? (
        <View className="p-5">
          <EsqueletoDetalhe />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : (
        <Formulario id={numero} dados={data} />
      )}
    </Tela>
  );
}

function Formulario({ id, dados }: { id: number; dados: PedidoDuplicacao }) {
  const pedir = usePedirDuplicacao(id);
  const [titulo, setTitulo] = useState(dados.titulo_sugerido);
  const [prazo, setPrazo] = useState(dataDoIso(dados.prazo_sugerido));
  const [gestor, setGestor] = useState<number | null>(dados.gestor_padrao);

  if (dados.ja_pedida) {
    return (
      <View className="gap-4 p-5">
        <Aviso cor={estado.alerta} icone="hourglass-outline">
          <Texto variante="legenda">Você já pediu a duplicação desta atividade — aguarde o gestor decidir.</Texto>
        </Aviso>
        <Botao titulo="Ver o pedido" icone="arrow-forward" onPress={() => router.replace(`/modulo/impulso/${dados.ja_pedida}` as Href)} />
      </View>
    );
  }

  const iso = isoDaData(prazo);
  const pronto = !!titulo.trim() && !!iso && iso >= dados.hoje && !!gestor;
  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <CabecalhoGrande titulo="Pedir cópia" subtitulo="O gestor aprova antes de entrar no seu Kanban" />
        <View className="gap-5 px-5">
          <Aviso cor={marca[500]} icone="copy-outline">
            <Texto variante="legenda">A cópia é sua, com a descrição, a recorrência e os passos da original. Depois de aprovada, ela entra no seu Kanban.</Texto>
          </Aviso>
          <Campo rotulo="Título da cópia *" value={titulo} onChangeText={setTitulo} maxLength={200} />
          <CampoData rotulo="Prazo *" valor={prazo} aoMudar={setPrazo} hoje={dados.hoje} erro={iso && iso < dados.hoje ? 'O prazo não pode ser anterior a hoje.' : null} />
          {dados.gestores.length ? (
            <Seletor rotulo="Gestor que aprova *" placeholder="Selecione…" itens={dados.gestores} valor={gestor} aoEscolher={setGestor} />
          ) : (
            <Texto variante="legenda" tom="perigo">
              Não há gestor do Impulso no seu setor para aprovar o pedido.
            </Texto>
          )}
          {dados.passos.length ? (
            <View className="gap-1">
              <Texto variante="legenda" tom="suave">{`Passos que vão junto (${dados.passos.length})`}</Texto>
              {dados.passos.map((p, i) => (
                <Texto key={i} variante="legenda" tom="fraco">
                  {`• ${p}`}
                </Texto>
              ))}
            </View>
          ) : null}
          {pedir.isError ? (
            <Texto variante="legenda" tom="perigo">
              {mensagemDoErro(pedir.error)}
            </Texto>
          ) : null}
          <Botao
            titulo="Enviar o pedido"
            icone="paper-plane"
            desativado={!pronto}
            carregando={pedir.isPending}
            onPress={() =>
              gestor &&
              pedir.mutate(
                { titulo: titulo.trim(), prazo: iso, gestor },
                {
                  onSuccess: (r) => {
                    if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
                    router.replace(`/modulo/impulso/${r.meta_id}` as Href);
                    setTimeout(() => Alert.alert('Pedido enviado', [r.mensagem, ...r.avisos].join('\n\n')), 350);
                  },
                },
              )
            }
          />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
