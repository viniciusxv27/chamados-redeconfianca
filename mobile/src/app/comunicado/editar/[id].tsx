import * as Haptics from 'expo-haptics';
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { type ArquivoEscolhido, AvisoErro, BotoesAnexo, escolherArquivos, ListaArquivos } from '@/components/chamados/folha';
import { dentroDoLimite, FormularioComunicado, TEXTO_LIMITES, VALORES_VAZIOS, type ValoresComunicado } from '@/components/comunicados/formulario';
import { BarraDetalhe, Botao, EstadoErro, EsqueletoLista, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useEdicaoComunicado, useEditarComunicado } from '@/hooks/consultas';
import { mensagemDoErro } from '@/services/api';
import type { EdicaoComunicado } from '@/services/tipos';
import { useCores } from '@/providers/tema';

function valoresDa(e: EdicaoComunicado): ValoresComunicado {
  return {
    ...VALORES_VAZIOS,
    titulo: e.titulo,
    texto: e.texto,
    corTitulo: e.cor_titulo,
    publico: e.para_todos ? 'todos' : 'pessoas',
    pessoas: e.pessoas,
    fixado: e.fixado,
    popup: e.popup,
    obrigatorio: e.obrigatorio,
  };
}

/** Editar comunicado — /communications/<id>/edit/ (quem enviou ou o SUPERADMIN). */
export default function EditarComunicado() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const edicao = useEdicaoComunicado(numero);
  return (
    <Tela>
      <BarraDetalhe titulo="Editar comunicado" />
      {edicao.isPending ? (
        <View className="px-5">
          <EsqueletoLista quantos={3} />
        </View>
      ) : edicao.isError || !edicao.data ? (
        <EstadoErro mensagem={mensagemDoErro(edicao.error)} aoTentar={edicao.refetch} />
      ) : (
        <Formulario id={numero} inicial={edicao.data} />
      )}
    </Tela>
  );
}

function Formulario({ id, inicial }: { id: number; inicial: EdicaoComunicado }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const editar = useEditarComunicado(id);
  const [v, setV] = useState<ValoresComunicado>(() => valoresDa(inicial));
  const [erros, setErros] = useState<Record<string, string>>({});
  // Anexos (como a edição da web desde 07/12 e Word/Excel desde 09/12/2026): tirar os atuais e pôr novos.
  const [remover, setRemover] = useState<number[]>([]);
  const [novos, setNovos] = useState<ArquivoEscolhido[]>([]);
  const atuais = inicial.anexos ?? [];
  const ficam = atuais.length - remover.length;
  // A tela de edição da web mostra no máximo os destinatários carregados; muitos (300+) ficam como estão.
  const muitos = inicial.total_destinatarios > inicial.pessoas.length;

  function salvar() {
    const e: Record<string, string> = {};
    if (!v.titulo.trim()) e.titulo = 'Dê um título ao comunicado.';
    if (!v.texto.trim()) e.texto = 'Escreva a mensagem.';
    if (v.publico === 'pessoas' && !v.pessoas.length && !muitos) e.publico = 'Escolha pelo menos uma pessoa.';
    setErros(e);
    if (Object.keys(e).length) return;
    const corpo: Record<string, unknown> = {
      titulo: v.titulo.trim(),
      texto: v.texto,
      cor_titulo: v.corTitulo,
      para_todos: v.publico === 'todos',
      fixado: v.fixado,
      popup: v.popup,
      obrigatorio: v.obrigatorio,
    };
    if (v.publico === 'pessoas' && !muitos) corpo.pessoas = v.pessoas.map((p) => p.id);
    editar.mutate({ corpo, anexos: novos, remover }, {
      onSuccess: () => {
        if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        router.back();
      },
    });
  }

  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ padding: 20, gap: 18, paddingBottom: 40 }} keyboardShouldPersistTaps="handled">
        {muitos ? (
          <Texto variante="legenda" tom="fraco">
            {`Este comunicado tem ${inicial.total_destinatarios} destinatários: a lista fica como está (para mudar quem recebe, use o portal).`}
          </Texto>
        ) : null}
        <FormularioComunicado valores={v} aoMudar={(p) => (setV((a) => ({ ...a, ...p })), setErros({}))} grupos={[]} edicao erros={erros} />
        <View style={{ gap: 8 }}>
          <Texto variante="legenda" tom="suave">
            {TEXTO_LIMITES}
          </Texto>
          {atuais.map((a) => {
            const sai = remover.includes(a.id);
            return (
              <View key={a.id} className="flex-row items-center gap-3 rounded-md px-3 py-2.5" style={{ backgroundColor: cores.superficie, opacity: sai ? 0.5 : 1 }}>
                <Icone nome={a.tipo === 'imagem' ? 'image-outline' : a.tipo === 'video' ? 'videocam-outline' : 'document-outline'} tamanho={20} cor={marca[500]} />
                <Texto variante="legenda" numberOfLines={1} className="flex-1" style={sai ? { textDecorationLine: 'line-through' } : undefined}>
                  {`${a.nome}${a.rotulo ? ` · ${a.rotulo}` : ''}`}
                </Texto>
                <Pressionavel
                  onPress={() => setRemover((r) => (sai ? r.filter((x) => x !== a.id) : [...r, a.id]))}
                  hitSlop={8}
                  accessibilityLabel={sai ? `Manter ${a.nome}` : `Tirar ${a.nome}`}>
                  <Texto variante="legenda" style={{ color: sai ? marca[500] : estado.perigo }}>
                    {sai ? 'Manter' : 'Tirar'}
                  </Texto>
                </Pressionavel>
              </View>
            );
          })}
          <ListaArquivos arquivos={novos} aoRemover={(i) => setNovos((n) => n.filter((_, j) => j !== i))} />
          {ficam + novos.length < 20 ? (
            <BotoesAnexo
              aoEscolher={(origem) =>
                void escolherArquivos(origem, { videos: true }).then((escolhidos) => setNovos((n) => [...n, ...dentroDoLimite(escolhidos)].slice(0, Math.max(0, 20 - ficam))))
              }
              videos
            />
          ) : null}
        </View>
        <AvisoErro mensagem={editar.isError ? mensagemDoErro(editar.error) : null} />
      </ScrollView>
      <View style={{ paddingHorizontal: 20, paddingTop: 12, paddingBottom: Math.max(insets.bottom, 16), borderTopWidth: 1, borderTopColor: cores.borda, backgroundColor: cores.superficie }}>
        <Botao titulo="Salvar alterações" icone="checkmark" tamanho="lg" onPress={salvar} carregando={editar.isPending} />
      </View>
    </KeyboardAvoidingView>
  );
}
