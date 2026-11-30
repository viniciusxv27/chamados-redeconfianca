import * as Haptics from 'expo-haptics';
import { Image } from 'expo-image';
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { ArquivosEscolhidos, Aviso, CampoData, CampoFormatado, EscolhaEmChips, Interruptor, dataDoIso, isoDaData } from '@/components/modulos/impulso/form';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, EsqueletoDetalhe, EstadoErro, Tela, Texto } from '@/components/ui';
import { estado, marca, raios } from '@/constants/theme';
import { useEditarMeta, useFormularioEdicao } from '@/hooks/modulos/impulso';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoLocal, FormularioEdicao } from '@/services/modulos/impulso';

/**
 * Editar a atividade (/impulso/metas/<id>/editar/): quem gerencia muda tudo; o dono que cadastrou e não
 * começou corrige o prazo no mesmo mês; o ponto focal e o dono mexem só no texto. A régua é do portal.
 */
export default function EditarMetaImpulso() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data, isPending, isError, error, refetch } = useFormularioEdicao(numero);
  return (
    <Tela>
      <BarraDetalhe titulo="Editar meta" />
      {isPending ? (
        <View className="p-5">
          <EsqueletoDetalhe />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : (
        <Formulario dados={data} />
      )}
    </Tela>
  );
}

function Formulario({ dados }: { dados: FormularioEdicao }) {
  const editar = useEditarMeta(dados.id);
  const [titulo, setTitulo] = useState(dados.titulo);
  const [descricao, setDescricao] = useState(dados.descricao);
  const [prazo, setPrazo] = useState(dataDoIso(dados.prazo));
  const [prioridade, setPrioridade] = useState(dados.prioridade);
  const [recorrencia, setRecorrencia] = useState(dados.recorrencia);
  const [diasUteis, setDiasUteis] = useState(dados.apenas_dias_uteis);
  const [foto, setFoto] = useState<ArquivoLocal[]>([]);
  const [audio, setAudio] = useState<ArquivoLocal[]>([]);
  const [tirarFoto, setTirarFoto] = useState(false);
  const [tirarAudio, setTirarAudio] = useState(false);
  const [erros, setErros] = useState<Record<string, string>>({});
  const prazoLivre = dados.manda_no_prazo;

  function salvar() {
    const e: Record<string, string> = {};
    if (!titulo.trim()) e.titulo = 'Título é obrigatório.';
    if (prazoLivre && !isoDaData(prazo)) e.prazo = 'Informe o prazo (DD/MM/AAAA).';
    setErros(e);
    if (Object.keys(e).length) return;
    editar.mutate(
      {
        titulo: titulo.trim(),
        descricao: descricao.trim(),
        prazo: prazoLivre ? isoDaData(prazo) : undefined,
        prioridade,
        recorrencia: prazoLivre ? recorrencia : undefined,
        apenas_dias_uteis: prazoLivre ? recorrencia !== 'UNICA' && diasUteis : dados.apenas_dias_uteis,
        tirar_foto: tirarFoto && !foto.length,
        tirar_audio: tirarAudio && !audio.length,
        foto: foto[0] ?? null,
        audio: audio[0] ?? null,
      },
      {
        onSuccess: (r) => {
          if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
          router.back();
          const texto = [r.mensagem, ...(r.avisos ?? [])].filter(Boolean).join('\n\n');
          if (r.avisos?.length) setTimeout(() => Alert.alert('Atividade atualizada', texto), 350);
        },
      },
    );
  }

  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <CabecalhoGrande titulo="Editar meta" subtitulo="Confiar" />
        <View className="gap-5 px-5">
          {dados.ideia_de_origem ? (
            <Aviso cor={estado.alerta} icone="bulb-outline">
              <Texto variante="legenda">
                {dados.sou_ponto_focal
                  ? 'Esta atividade nasceu de uma ideia aprovada e você é o ponto focal: ajuste o texto e quebre em passos. O prazo é o combinado na aprovação.'
                  : 'Esta atividade nasceu de uma ideia aprovada no Inovar.'}
              </Texto>
            </Aviso>
          ) : dados.sou_dono_so_texto ? (
            <Aviso cor={marca[500]} icone="information-circle-outline">
              <Texto variante="legenda">Você ajusta o título e a descrição. Prazo e recorrência ficam com o gestor.</Texto>
            </Aviso>
          ) : dados.corrige_cadastro ? (
            <Aviso cor={marca[500]} icone="information-circle-outline">
              <Texto variante="legenda">Você cadastrou e ainda não começou: dá para corrigir o prazo dentro do mesmo mês. Para outro mês, fale com o gestor.</Texto>
            </Aviso>
          ) : null}
          <Campo rotulo="Título *" value={titulo} onChangeText={setTitulo} maxLength={200} erro={erros.titulo} />
          <CampoFormatado rotulo="Descrição" valor={descricao} aoMudar={setDescricao} />

          <View className="gap-2">
            {dados.descricao_foto && !tirarFoto && !foto.length ? (
              <View className="gap-2">
                <Image source={{ uri: dados.descricao_foto }} style={{ width: '100%', height: 160, borderRadius: raios.md }} contentFit="cover" />
                <Botao titulo="Tirar a foto" icone="trash-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setTirarFoto(true)} />
              </View>
            ) : null}
            <ArquivosEscolhidos rotulo={dados.descricao_foto ? 'Trocar a foto da descrição' : 'Foto da descrição (opcional)'} arquivos={foto} aoMudar={setFoto} maximo={1} limiteMb={10} so="imagem" />
          </View>
          <View className="gap-2">
            {dados.descricao_audio && !tirarAudio && !audio.length ? (
              <Botao titulo="Tirar o áudio da descrição" icone="trash-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setTirarAudio(true)} />
            ) : null}
            <ArquivosEscolhidos rotulo={dados.descricao_audio ? 'Trocar o áudio da descrição' : 'Áudio da descrição (opcional)'} arquivos={audio} aoMudar={setAudio} maximo={1} limiteMb={25} so="audio" />
          </View>

          <EscolhaEmChips rotulo="Prioridade" opcoes={dados.prioridades} valor={prioridade} aoEscolher={setPrioridade} />
          {prazoLivre ? (
            <>
              <EscolhaEmChips rotulo="Recorrência" opcoes={dados.recorrencias} valor={recorrencia} aoEscolher={setRecorrencia} ajuda={dados.recorrencias.find((r) => r.valor === recorrencia)?.ajuda} />
              {recorrencia !== 'UNICA' ? (
                <Interruptor rotulo="Somente dias úteis" ajuda="Se uma ocorrência cair no sábado ou domingo, o prazo passa para a segunda-feira." valor={diasUteis} aoMudar={setDiasUteis} />
              ) : null}
              <CampoData rotulo="Prazo *" valor={prazo} aoMudar={setPrazo} erro={erros.prazo} />
            </>
          ) : (
            <Texto variante="legenda" tom="fraco">
              {`Prazo: ${dataDoIso(dados.prazo) || 'sem prazo'} · ${dados.recorrencias.find((r) => r.valor === dados.recorrencia)?.rotulo ?? ''}`}
            </Texto>
          )}

          {editar.isError ? (
            <Aviso cor={estado.perigo} icone="alert-circle-outline">
              <Texto variante="legenda">{mensagemDoErro(editar.error)}</Texto>
            </Aviso>
          ) : null}
          <Botao titulo="Salvar" icone="checkmark" carregando={editar.isPending} onPress={salvar} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
