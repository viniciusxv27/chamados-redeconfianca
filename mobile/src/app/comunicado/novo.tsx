import * as Haptics from 'expo-haptics';
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { AvisoErro, escolherArquivos } from '@/components/chamados/folha';
import { FormularioComunicado, VALORES_VAZIOS, type ValoresComunicado } from '@/components/comunicados/formulario';
import { Botao, BotaoIcone, EstadoErro, EsqueletoLista, Tela, Texto } from '@/components/ui';
import { useCriarComunicado, useOpcoesComunicado } from '@/hooks/consultas';
import { mensagemDoErro } from '@/services/api';
import { useCores } from '@/providers/tema';

const LIMITE_MB = { imagem: 20, video: 100, pdf: 30 };

/** Novo comunicado — o /communications/create/ da web (quem pode criar: can_create_communications). */
export default function NovoComunicado() {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const opcoes = useOpcoesComunicado();
  const criar = useCriarComunicado();
  const [v, setV] = useState<ValoresComunicado>(VALORES_VAZIOS);
  const [erros, setErros] = useState<Record<string, string>>({});

  function mudar(parte: Partial<ValoresComunicado>) {
    setV((atual) => ({ ...atual, ...parte }));
    setErros({});
  }

  async function anexar(origem: 'camera' | 'fotos' | 'arquivo') {
    const novos = await escolherArquivos(origem, { videos: true });
    const recusados = novos.filter((a) => {
      const tipo = a.tipo.startsWith('video/') ? 'video' : a.tipo.includes('pdf') ? 'pdf' : 'imagem';
      return (a.tamanho ?? 0) > LIMITE_MB[tipo] * 1024 * 1024;
    });
    if (recusados.length) Alert.alert('Arquivo grande demais', 'Imagem até 20 MB, vídeo até 100 MB e PDF até 30 MB.');
    const maximo = opcoes.data?.maximo_anexos ?? 20;
    setV((atual) => ({ ...atual, anexos: [...atual.anexos, ...novos.filter((a) => !recusados.includes(a))].slice(0, maximo) }));
  }

  function enviar() {
    const e: Record<string, string> = {};
    if (!v.titulo.trim()) e.titulo = 'Dê um título ao comunicado.';
    if (!v.texto.trim()) e.texto = 'Escreva a mensagem.';
    if (v.publico === 'pessoas' && !v.pessoas.length) e.publico = 'Escolha pelo menos uma pessoa.';
    if (v.publico === 'grupos' && !v.grupos.length) e.publico = 'Escolha pelo menos um grupo.';
    setErros(e);
    if (Object.keys(e).length) return;
    const mandar = () =>
      criar.mutate(
        {
          titulo: v.titulo.trim(),
          texto: v.texto.trim(),
          paraTodos: v.publico === 'todos',
          pessoas: v.publico === 'pessoas' ? v.pessoas.map((p) => p.id) : [],
          grupos: v.publico === 'grupos' ? v.grupos : [],
          fixado: v.fixado,
          popup: v.popup,
          obrigatorio: v.obrigatorio,
          corTitulo: v.corTitulo || undefined,
          anexos: v.anexos,
        },
        {
          onSuccess: (r) => {
            if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
            router.replace({ pathname: '/comunicado/[id]', params: { id: String(r.id) } } as unknown as Href);
          },
        },
      );
    if (v.publico === 'todos') {
      Alert.alert('Enviar para todos?', 'O comunicado vai para a rede inteira, com aviso no sino, no celular e no WhatsApp.', [
        { text: 'Cancelar', style: 'cancel' },
        { text: 'Enviar', onPress: mandar },
      ]);
    } else mandar();
  }

  return (
    <Tela>
      <View className="flex-row items-center justify-between px-5 pb-3" style={{ paddingTop: Platform.OS === 'ios' ? 14 : insets.top + 10 }}>
        <View>
          <Texto variante="rotulo" tom="fraco">
            Comunicados
          </Texto>
          <Texto variante="titulo2">Novo comunicado</Texto>
        </View>
        <BotaoIcone icone="close" rotulo="Fechar" onPress={() => router.back()} />
      </View>
      {opcoes.isPending ? (
        <View className="px-5">
          <EsqueletoLista quantos={3} />
        </View>
      ) : opcoes.isError ? (
        <EstadoErro mensagem={mensagemDoErro(opcoes.error)} aoTentar={opcoes.refetch} />
      ) : (
        <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <ScrollView contentContainerStyle={{ padding: 20, gap: 18, paddingBottom: 40 }} keyboardShouldPersistTaps="handled">
            <FormularioComunicado valores={v} aoMudar={mudar} grupos={opcoes.data?.grupos ?? []} aoEscolherAnexo={(o) => void anexar(o)} erros={erros} />
            <AvisoErro mensagem={criar.isError ? mensagemDoErro(criar.error) : null} />
          </ScrollView>
          <View style={{ paddingHorizontal: 20, paddingTop: 12, paddingBottom: Math.max(insets.bottom, 16), borderTopWidth: 1, borderTopColor: cores.borda, backgroundColor: cores.superficie }}>
            <Botao titulo={criar.isPending ? 'Enviando…' : 'Publicar comunicado'} icone="paper-plane" tamanho="lg" onPress={enviar} carregando={criar.isPending} />
          </View>
        </KeyboardAvoidingView>
      )}
    </Tela>
  );
}
